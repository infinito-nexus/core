# Workflow Dependency Map

How the workflows under `.github/workflows/` trigger and call each other.
Solid arrows: `workflow_call` (`uses:`) or job `needs`. Dotted arrows:
indirect coupling (CLI dispatch, shared concurrency group). Per-workflow
inputs and descriptions: [workflows.md](../../docs/contributing/tools/github/actions/workflows.md).

## CI pipeline

```mermaid
flowchart TB
    push["push: main, feature/**, fix/**"] --> epl["entry-push-latest.yml"]
    pr["pull_request: opened, synchronize, reopened, ready_for_review"] --> eprc["entry-pr-change-orchestrate.yml"]
    dispatch["workflow_dispatch"] --> eman["entry-manual-steer.yml"]

    epl --> orch["call-orchestrator.yml"]
    epl -->|"version tag on main"| relv["call-release-version.yml"]
    eprc --> orch
    eprc -->|"fork PRs: privileged prebuild"| imgbuild["call-images-build-ci.yml"]
    eprc -->|"fork PRs: privileged prebuild"| imgmirror["call-images-mirror-missing.yml"]
    eman --> orch

    subgraph orchestrator["call-orchestrator.yml jobs"]
        waitfork["wait-fork-prereq-run"] --> forkready["fork-prereqs-ready"]

        lintwf["call-lint.yml: make lint"]
        testwf["call-test.yml: make test, split over five jobs"]
        codeql["cron-security-codeql.yml"]
        buildci["build-ci-images: call-images-build-ci.yml"] --> dns["call-test-dns.yml"]
        mirror["call-images-mirror-missing.yml"]
        vulndb["call-vulnerability-db.yml"]

        subgraph chain["chunk chain"]
            chunk0["test-deploy-chunk-0"]
            chunk0 --> chunk1["test-deploy-chunk-1"]
            chunk1 --> chunk2["test-deploy-chunk-2"]
            chunk2 --> chunk3["test-deploy-chunk-3"]
            chunk3 --> chunk4["test-deploy-chunk-4"]
            chunk4 --> chunk5["test-deploy-chunk-5"]
            beside["test-deploy-chunk-beside: chunks 1 to 5 without the chunk gate"]
        end

        lintwf --> chain
        testwf --> chain
        dns --> chain
        mirror --> chain
        buildci --> chain
        vulndb --> chain

        chunk0 --> smoke["call-test-runner-smoke.yml"]
        chain --> report["report-main-failures"]

        install["call-test-install.yml"]
        swarmdata["test-swarm-data: call-test-swarm-data.yml (INFINITO_CI_SWARM_DATA)"]
        k3sdata["test-kubernetes-data: call-test-kubernetes-data.yml (INFINITO_CI_KUBERNETES_DATA)"]
        mirror --> devenv["test-workspace: call-test-workspace.yml"]

        chain --> donegate["done"]
        smoke --> donegate
        swarmdata --> donegate
        k3sdata --> donegate
        install --> donegate
        devenv --> donegate
    end

    chunk0 --> deploy["call-test-deploy.yml"]
    chunk1 --> deploy
    chunk2 --> deploy
    beside --> deploy
```

### Test and lint jobs

[call-test.yml](call-test.yml) splits `make test` over five jobs, each on its own runner: three for `integration`, one for `unit`, and one for `lint-external` (the external and lint suites side by side). Each passes its suites as `targets`. The three integration jobs split the suite by file, and `test_share` names the part of each, such as `1/3`. Together the jobs run exactly the four suites of `make test`, each test once. `fail-fast` is off so every job reports, and the `🧪 Test` job fails unless all five passed. Each job restores the JUnit reports of its own last run (same branch first, then `main`) so the longest-first order and the worker split see real durations, drops every restored report the run did not rewrite before the summary and the upload, and saves its fresh reports per commit.

[call-lint.yml](call-lint.yml) keys the ansible-lint stamp `build/ansible-lint.stamp` ([stamp.sh](../../scripts/lint/ansible/stamp.sh)) by the fingerprint of everything ansible-lint reads, tool versions included. A run whose inputs a green run already linted restores the stamp and skips ansible-lint; the playbook syntax check always runs. Only a run that did not restore the stamp and linted green saves one.

## Sweeps and chunks

A **sweep** is one orchestrator run. It builds a single ordered list of
`role#variant` rows, assigns each row a deploy mode and a network mode, and
deploys the list in **chunk** blocks, one after the other or
[side by side](#when-chunks-run-side-by-side).

### Why chunks exist

GitHub cancels a job that has sat queued for 24 hours. That clock starts when
the job is queued, not when the run starts, and a `needs:` edge delays queueing
until the dependency completes. A run that queues its whole matrix at once
leaves the tail waiting past the cut, where it dies unrun. Deploying in chunks
chained on `needs:` restarts the clock per chunk.

The chunk size is what makes that safe, and `cli.meta.ci.slots` derives it
rather than pinning it:

```text
waves      = floor(INFINITO_CI_QUEUE_HOURS / the deploy job's timeout-minutes)
chunk size = min(INFINITO_CI_CONCURRENCY * waves, 256)
```

Each chunk is one job matrix, and GitHub generates at most 256 jobs from one
matrix, so no runner count grows a chunk past that.

Assuming every job burns its full timeout is deliberately pessimistic — no job
can outlast it — so the estimate can only overshoot the real drain time. With
the current constants that is 4 waves of 20 runners, so 80 rows per chunk, and
the last job of a chunk starts around t=18h, well inside the 24h window.

The repository variables `CI_CONCURRENCY` and `CI_JOB_LIMIT` override the
`default.env` values `INFINITO_CI_CONCURRENCY` and `INFINITO_CI_JOB_LIMIT`;
unset or empty keeps them. `call-validation.yml` and `call-test-deploy.yml`
forward both in their workflow-level `env:`, so the batch count and every
chunk's cut use the same size. An account that runs 500 jobs at once (GitHub
Enterprise) fills every chunk to the 256-row matrix cap. See
[configuration.md](../../docs/contributing/tools/github/actions/configuration.md).

### How many chunks a sweep spends

`INFINITO_CI_JOB_LIMIT` is a deploy-planning budget: the planner subtracts the
jobs every run reserves from it and spends the rest on deploy rows. It does not
admit or stop other jobs, so lint, test and image jobs run regardless, and a run
that never reaches deploy planning (the pull request fast lane with deploy
disabled) never reads it. A positive value must exceed the reserved jobs plus
the worst entry-workflow overhead, else deploy planning aborts naming that
minimum; the selection validation only counts the priority batches and the
rows that could run side by side under it and never aborts. The breakdown prints with
`INFINITO_CI_JOB_LIMIT=0 python -m cli.meta.ci.slots --matrix`, which works
even while the configured limit is too low. The same planner serves a
standalone dispatch of `call-test-deploy.yml`, which therefore needs the same
minimum; clear the variable or set `0` before
such a dispatch. `0` (the
default) sets no cap. Then `available`, the most rows one sweep may deploy
across all its chunks, is every declared chunk block filled to the chunk size;
a priority chunk shorter than a block leaves part of that ceiling unused. A set
cap is the second ceiling: `slots` counts every non-deploy job the
orchestrator chain spawns, subtracts the worst `entry-*.yml` overhead, and what
remains is `available`. Rows beyond `available` roll into the next sweep,
which starts reading the regular line at an offset (`cli.meta.ci.chunks`), so
consecutive sweeps walk the whole list instead of re-testing the same head
forever.

GitHub Actions cannot generate a variable number of jobs, so the chunk blocks
are written out in the orchestrator. `INFINITO_CI_MAX_CHUNKS` must equal how
many exist there — `slots` plans a sweep against that key, and a sweep planned
larger than the chain silently drops its tail. Under a run job cap, declare
one block more than `available` fills (`ceil(available / chunk size) + 1`):
the split receives
every declared block, so after a short priority chunk the regular rows still
fill the rest of the budget. Blocks whose slice comes back empty skip
themselves and cost nothing.

Run `python -m cli.meta.ci.slots --matrix` to see the whole budget.

### When chunks run side by side

A run with `chunk_gate: false` never stops at a red chunk, so its chunks wait
for each other only to share the runners. The selection job of such a run counts
the deploy rows of the whole sweep (`cli.meta.ci.matrix --beside`):

```text
rows side by side = INFINITO_CI_CONCURRENCY - every other job of the run
```

- When the sweep fits, the job writes chunks 1 to 5 into its `beside` output and
  `test-deploy-chunk-beside` starts them together with chunk 0. An empty chunk
  is written too, so no row depends on the count. A resumed run leaves out every
  chunk below its start. The run then lasts as long as its longest chunk instead
  of the sum of all chunks.
- With `queue_rows: true`, which a release push and the `🏃 Marathon` label of a
  pull request set, the rows may also wait for a runner. The sweep fits when its
  last row still starts inside the queue window, `rows side by side * waves`.
- When it does not fit, `beside` is `[]` and the chain runs one chunk after the
  other, so the 24 hours of the queue and the priority line keep their meaning.

With 500 jobs at once 434 rows fit; with the 20 of `default.env` none do. A run
with the chunk gate never asks and always keeps the chain. The count assumes the
runners are free, like the chunk size does: rows of another run take their
places from the same account.

### Priority

`priority` names the roles that lead. They sort to the head of the list and the
split forces a chunk boundary at the priority/regular seam, so a chunk is
either all priority or all regular — the seam chunk stays short rather than
being topped up. That is what guarantees every priority row is deployed before
the first regular one starts while the chunks run in line. Side by side the
priority chunks start in the same minute as the regular ones, because every row
has a runner. Priority rows never move with the sweep offset.

Each chunk block shows up as `<keycap> Batch`, from `0️⃣ Batch` to `5️⃣ Batch`,
and its discover job as `🔍 Batch <index>`. A batch that holds priority rows
wears a trailing `⭐` on both (`0️⃣ Batch ⭐`, `🔍 Batch 0 ⭐`); its deploy rows
carry no star of their own. The selection job counts those batches before any
of them runs and exposes the count as its `starred` output
(`cli.meta.ci.matrix --priority-chunks`); batch `N` is starred while that count
exceeds `N`.

They are also the rows a run must not sample. A priority row is deployed in
**every combination it can take** — each variant, in each mode its role offers,
and on the modes that carry the network axis once per node network mode the
role can be served in (`clearnet`, `tor`, `multi`) — all within the same sweep.
A 3-variant role offering compose and swarm therefore becomes
3 × 2 × 3 = **18 jobs**, not 3. That is the point of naming a role in
`priority`: it is proven everywhere at once instead of over several sweeps.

An explicit `network` input still wins over the full coverage: `clearnet`,
`tor` and `multi` are operator narrowings. A variant that pins
`services.tor.enabled` to false only ever runs on clearnet regardless, and so
does a role without a `tor` bond unless its deploy pulls the Tor provider in,
which adds `multi`.

### Selection tokens

An entry in `whitelist` or `priority` is a role name that MAY pin the axes the
row would otherwise be assigned. Two spellings are accepted:

| Form | Example |
|---|---|
| ASCII | `web-app-nextcloud#0,2@swarm+tor%debian/zfs:arm64&direct~ha` |
| the job label, pasted back out of the failed run | `🐳🧅🛣️🌀🦓🦾🔺𓏛Nextcloud#0` |

| Separator | Axis | Values |
|---|---|---|
| `#` | variants | comma-separated indices |
| `@` | deploy mode | `compose`, `swarm`, `kubernetes`, `host` |
| `+` | network mode | `clearnet`, `tor`, `multi` |
| `%` | distro | `arch`, `debian`, `ubuntu`, `fedora`, `centos` |
| `/` | filesystem | `zfs`, `btrfs`, `ext4` |
| `:` | architecture | `amd64`, `arm64` |
| `&` | mesh | `vpn`, `direct` |
| `~` | db topology (needs the axis on) | `standalone`, `ha` |

The network mode is a `+` suffix rather than a `-tor` suffix because a role id
may itself end in `-tor`.

What a token leaves open belongs to the line it stands in: `priority` covers
every remaining combination in one sweep, `whitelist` keeps the rotation and
the row's position in the matrix. A pin the row cannot take aborts the matrix
rather than dropping the row, because a dropped row would report a green run
for a combination that never ran. Such a pin is `@swarm` on a role without its
own stack, `+tor` on a variant that pins `services.tor.enabled` false, `+multi`
on a role with `reachability.single_mode: true`, or any axis that fights the
run's own `mode`, `network`, `distros`, `filesystem` or `architectures` input,
or `:arm64` on a role whose `meta/services.yml` declares
`architectures: [amd64]`, or `%centos:arm64` on a row installing a package whose
`meta/packages.yml` centos entry declares `architectures: [amd64]`. Such a
package entry narrows only its own distro and architecture pair: an unpinned
row that draws it moves to another architecture of the same distro, so the
role keeps every other pair.

That is also what a retrigger replays: `--failed` reads the glyphs off the failed
job's title and writes them back as a token, so the row comes back in the mode,
network mode, distribution and architecture it died on rather than on whatever
the rotation would pick next. The architecture is replayed because it is the
machine the job ran on, not a preference it could fall back from, unless a
package entry no longer publishes that pair: the replay then keeps the distro,
drops the architecture and warns. The
filesystem is deliberately left out. A title states the
kind the matrix *assigned*, which a deploy is allowed to fall back from, so
pinning it would both misstate what the job ran on and turn the kind into a
demand, failing the retrigger on the very condition the fallback absorbs.

A role whose stage lies outside the run's `lifecycles` has no row, so no job deploys it.
When the priority line or the whitelist names it, the plan says `not deployed: <role> (<stage>)` below its table, and the selection check says the same in one warning.
A manual run that names such a role in `priority` or `whitelist` aborts instead, and the message gives the stage to add to `lifecycles`.
A whitelist that comes from the diff never aborts a manual run for this reason.

### Mode, network, distro, filesystem and architecture

A row deploys its node in one network mode, handed to the inventory as
`NETWORK_MODE`. The modes a row can take follow its role
([network_modes.md](../../docs/contributing/design/network_modes.md)): a
variant that pins `services.tor.enabled` false only takes `clearnet`; a role
without a `tor` bond takes `clearnet`, plus `multi` when the `services` closure
of its discovery row names the Tor provider, where the node runs Tor and the
role stays on clearnet; `reachability.modes` drops every mode that needs a network
the role excludes; `reachability.single_mode` drops `multi`; the Tor provider
never takes `clearnet`. The `network` input decides what the axis is allowed
to do at all:

| Value | Effect |
|---|---|
| `auto` | rotates over the modes the row can take; a priority row covers all of them in one sweep |
| `clearnet` | every row runs without Tor, the provider disabled |
| `tor` | the rows that can be served onion-only run in `tor`; the rest are dropped |
| `multi` | the rows that can be served on both networks run in `multi`; the rest are dropped |

A `multi` row runs the role's Playwright suite once, on the clearnet or the
onion URL picked at random, together with the shared cross-network leak spec.

The `vpn` input does the same for the WireGuard mesh on swarm rows: `auto`
rotates it, `enforced` meshes every swarm row and `disabled` none. A compose
row never takes the mesh. `meshes` names the WireGuard layout a meshed row
deploys, empty meaning `INFINITO_SWARM_MESHES` from `default.env`; pointing it at
an `inventories/examples/*/wireguard.yml` with `vpn: enforced` and `mode: swarm`
is how an example is deployed in CI.

The `migration` input drives the migration axis: 🪜 upgrade, 🆕 fresh. A migration row deploys its
role twice on one runner: pass 1 from the role's baseline release with that
release's own tooling (a self-contained clone of the tag: its `dedicated.sh` for
host and compose rows, its swarm matrix for swarm rows), pass 2 from the tree
under test on the same stack, keeping the Docker root, the stack volumes and
the credentials of the inventory pass 1 generated (`cli.meta.ci.carry` drops
every other key, init rebuilds them). A host or compose row then removes the
apps only the baseline's dependencies took in (`cli.meta.ci.carry.dropped`): a
server would keep them in its inventory, here they would run on with the
credentials pass 2 rotates away. Before pass 1,
`compat.sh checkout` turns the `when:` of the baseline's `test-e2e-playwright`
and `test-e2e-cli` includes to `false` in its checkout, in every mode, and
fails the row when it cannot find either gate, and drops the `-v` of its
`compose down` teardown; pass 2 and every row without
migration run the tests. The baseline is, per versioned
dependency of `meta/services.yml` (an `image` with a `version`, a `repository`
with a `ref`), the newest release tag whose major is lower than at `HEAD`, and
the oldest of those across the dependencies. A dependency without a lower
major in any release falls back to the oldest release tag carrying a lower
minor or patch version of the same major (`15.6` before `15.8`, `15.6-alpine`
before `15.8-alpine`, `v2.3.0` before `v2.4.1`); an equal version or one that
cannot be ordered is no candidate. The candidates are only the release tags
from `BASELINE_FLOOR` (`utils/github/variant/baseline.py`) on, in which the
role declares the row's variant indices (pass 1 deploys the row's variant
index unchanged, so a variant is the one at the same position of the
baseline's `meta/variants.yml`), whose own tooling can run the row's deploy
mode in pass 1 (`dedicated.sh` for
host and compose, `utils/tests/swarm/matrix.py` for swarm) and whose own CI
deployed on the row's architecture (`cli/meta/ci/architectures.py` for
arm64), because pass 1 pulls the baseline's images on the row's runner and an
older release may pin an image never published for that architecture. One
role can therefore have a different baseline per mode, architecture and
variant, or none in one of them, and a migrating row draws only from the
architectures that have one.

A release whose own deploy is known to fail in pass 1 is marked broken and is
no candidate. The root `meta/migration.yml` marks tags broken across roles,
each entry carrying `scope` (`all` or a list of role ids); a role's own
`roles/<role>/meta/migration.yml` marks tags broken for that role alone and
carries no `scope`. Both list entries under `broken:` with `tag` (a release
tag), `task` (the failing task, as the deploy log names it) and `reason`, and
the resolution merges them. The mark belongs to the role whose row deployed
the baseline, even when the failing task is in a role that row pulls in. A
skipped tag hands over to the next eligible one; a role with no eligible tag
left has no baseline, so its rows install fresh instead of failing, and
`cli.meta.ci.baseline` names the skipped tags with their reasons.
`tests/lint/ansible/roles/meta/test_migration_markers.py` refuses an entry
missing a key, naming no release tag or one older than `BASELINE_FLOOR`
(stale), or scoping an unknown role.
`python -m cli.meta.ci.baseline [--mode <mode>] [--architecture <arch>] [--variant <i>] [--latest] <role>` prints, per mode and architecture, the baseline (with `--latest` the one a `latest` run takes) and, per dependency, its version there and at `HEAD` and which rule chose it.
Versions without a leading numeric major are ignored.
The baseline is deterministic; only whether a row upgrades or installs fresh rotates.
Only a row whose role has a baseline in the row's mode can migrate:

| Value | Effect |
|---|---|
| `auto` | rotates the axis over the rows with a baseline; a priority row runs both a fresh and a migration deploy |
| `enabled` | every row with a baseline migrates |
| `latest` | every row migrates from the newest release that can deploy it, whether or not a dependency version changed since; a tag marked broken for the role is skipped |
| `disabled` | no row migrates and no baseline is resolved |

Every row's title carries one migration glyph after the engine glyph, 🪜 for
an upgrade and 🆕 for a fresh install, for example
`🐳🌐🛣️🌀🦓🖥️🔺🪜Nextcloud#0`. The plan table shows that glyph in its 🪜
column, and on an upgrade row names the baseline tag and each migrated
dependency's version there in 🛫 Origin and `HEAD` with the same dependencies'
versions in 🛬 Destination. A selection token pins the axis with `^on` or
`^off` (`web-app-nextcloud#0@compose^on`); a pasted title pins it through its
glyph. A failed pass 1 fails the job with
`Baseline deploy failed (<tag>)`, a failed pass 2 with
`Upgrade deploy failed (from <tag>)`, and both passes append their outcome to
the job summary.

A swarm row deploys the tree under test twice and tests after each deploy.
A role lists the variants whose swarm row is too long for one job under `swarm.two_jobs` in its `meta/tests.yml`; such a row runs as two jobs on the same axes.
🥇 behind the migration glyph marks the first job: the first deploy with all its tests.
🥈 marks the second job: the first deploy without those tests, then the second deploy with all of them.
A split row whose 🥈 is still too long is listed under `swarm.third_job` too: 🥉 deploys what 🥈 deploys, and after the second deploy 🥈 runs the browser tests, 🥉 the CLI tests and the detached services.
Browser suites that still do not fit move to 🏅, 🏆 and 🎀, listed per variant under `swarm.browser_jobs`: `suites` names the services whose suites the job runs, `after` the deploy, `first` or `second`, after which it runs them.
The job that held these suites skips exactly them, and each of the new jobs also runs the suite of the identity provider, which creates the users.
`swarm.prune_floor_mib` gives a variant with enough free disk a lower limit below which the first deploy of its untested jobs cleans Docker up.
On an upgrade row every job deploys the baseline release first.
A role whose Playwright suite reads after the second deploy what it planted after the first sets `swarm.spans_deploys`, and its suite runs after both deploys of 🥈.
The plan holds all jobs of a row or none, and a selection token or a pasted title always brings all.

`distros`, `filesystem` and `architectures` narrow the pools the other axes
draw from. All three default to empty, which means the whole declared set. That
is what a sweep wants, because the rows are spread over the pool rather than all
sharing one value. Narrowing is for chasing a single distribution, filesystem or
architecture.

The architecture is the one axis a deploy job cannot apply to itself: the distro
is installed and the filesystem is built, but the CPU arrives with the runner.
The matrix therefore carries the runner label with the row (`ubuntu-26.04` for
amd64, `ubuntu-24.04-arm` for arm64), `runs-on` reads it, and the job asserts
`uname -m` against what it was assigned before deploying anything, so a label
that stops resolving to arm64 hardware fails loudly instead of reporting an
arm64 row green from an amd64 machine.

A role that only one architecture can run declares it on its primary service
entity, next to `modes`:

```yaml
<primary_entity>:
  architectures:
    - amd64
```

The row then draws from that intersection instead of the run's whole pool, and
so does every row whose variant deploys that role, as the deploy planner resolves it. A
role and a run that permit nothing in common abort the matrix rather than
dropping the row.

Whether the assigned filesystem is binding depends on who chose it:

| How the row got its kind | The kind is | A host that cannot serve it |
|---|---|---|
| the rotation, from a pool of two or more (every automatic run) | a preference | falls back inside the pool, and says so in the step summary |
| the rotation, from a pool of exactly one (`filesystem: zfs`) | a demand | fails the row |
| a selection token (`role#0/zfs`) | a demand | fails the row |

A pool of two or more stays a preference because the matrix already narrowed
each row to one kind out of it: falling back to the other kind the run allowed
is inside what the operator asked for, while failing the row is not. A run whose
whole pool is unservable fails rather than leaving the pool.

The narrow case is what a deploy job actually sees, because the matrix hands
every row exactly one kind. Reading that narrowness as a demand would turn every
condition the applying step tolerates into a red row on every deploy: a loop
device it could not claim, a pool another job still holds. The run's own input
decides instead.

A fallback is reported, never silent. The job title and artifact name carry the
kind the matrix *assigned*, while
[docker_dataroot.sh](../../scripts/tests/deploy/utils/filesystem/docker_dataroot.sh)
writes the *effective* filesystem and the reason into the step summary. When a
run has to prove a filesystem-dependent path, read the summary rather than the
title, or name the kind on the run to make it a demand. The snapshot mode of
`svc-bkp-volume-2-local` is the case that matters: it only engages on btrfs and
zfs.

The userland tools are baked into every distro image by
[filesystem.sh](../../scripts/install/filesystem.sh); the kernel side comes from
the host.

For **regular** rows every axis is a deterministic rotation over the row's
position in the global list and the sweep number, never random, so a red job
reproduces by re-running the same sweep:

| Axis | Rotation |
|---|---|
| mode | `(position + sweep) % len(modes the role offers)` |
| network | `(position + sweep // 2) % len(network modes the row can take)` |
| vpn (swarm rows) | `(position // 2 + sweep // 4) % 2` |
| 🪜/🆕 migration (rows with a baseline) | `(position // 4 + sweep // 8) % 2` |
| distro | `(position + sweep) % len(distro pool)` |
| filesystem | `(position // len(distro pool) + sweep) % len(filesystem pool)` |
| architecture | `(position + sweep) % len(architecture pool)` |
| 🔬 vulnerability engine | `(position // (len(distro pool) * len(filesystem pool)) + sweep) % 3` over 🔺 trivy, 🍇 grype, 🐙 osv |
| db topology (swarm rows, opt-in) | `(position // 4 + sweep // 4) % 2` over `standalone`, `ha` |

The db topology axis is off by default because the HA lab (3 managers, 1 worker, 1 backup host) needs more runner resources than the 1+2 lab.
Enable it with the `db_topology` dispatch input of `call-test-deploy.yml` or the `INFINITO_CI_DB_TOPOLOGY` repository variable.
While it is off, the rows, rotations and labels are those of a run without the axis, and every entry still carries `db_topology` (empty) and `kill_primary` (`false`), because the deploy workflow reads both keys.
While it is on, every swarm row carries `db_topology` (exported to the deploy as `INFINITO_SWARM_DB_TOPOLOGY`) and its glyph (`🔱` HA, `☝️` standalone) after the architecture glyph.
Priority swarm rows deploy both topologies, and HA rows set `kill_primary` (`INFINITO_CI_KILL_PRIMARY`) for the kill-the-primary probe: it kills the node that holds the database primary. When that node also runs the manager-pinned application, the drill first kills the primary's container there to move the primary to another node and then kills that node; only a primary that stays put, or a node kill that would cost the Raft quorum, ends in a container kill, and the drill log says which.
An HA row is never meshed, whatever the vpn axis picks: the WireGuard mesh hangs off one `svc-swarm-manager` hub, and the HA lab runs three managers.
On `sweep // 4` the axis never moves in lockstep with the mode or the network mode, so a row walks every mode/network/topology combination over its sweeps.
It reads `position // 4` because the mode rotation puts every swarm row of a sweep on one position parity and the vpn axis reads `position // 2`, so one sweep deploys both topologies across its swarm rows.

The HA database stack has its own gate, `call-test-swarm-data.yml`, which injects real faults (primary container kill, node crash, node hang, node partition) into each engine's HA form and checks the write gap and acknowledged-write loss against the failover budget.
The orchestrator runs it on every pull request, push and manual sweep when the `INFINITO_CI_SWARM_DATA` repository variable is `true`, so it inherits the entry's draft gating, job budget and superseded-run cancellation.
A manual run starts it without that variable: its `failover` input names one engine or `all`.
It is off by default because it runs two jobs per engine, an `in-place` and a `rebuild` part, and each holds a runner for three to four hours.
`cron-test-swarm-data.yml` runs the same suite nightly on the default branch when `INFINITO_CI_SWARM_DATA_NIGHTLY` is `true`, and on manual dispatch.
The central engines on Kubernetes have a gate of their own, `call-test-kubernetes-data.yml`, which deploys one engine and one app onto the k3s lab and then causes each fault of [utils/roles/db/faults](../../utils/roles/db/faults/setting.py).
The orchestrator runs it when the `INFINITO_CI_KUBERNETES_DATA` repository variable is `true`.
A manual run starts it without that variable: its `kubernetes_data` input names one engine or `all`.
It is off by default because MariaDB, OpenLDAP, PostgreSQL and Redis have the parts `servers` and `instances`, and each part holds a runner for up to three hours. MariaDB also has the part `restore`.
`cron-test-kubernetes-data.yml` runs it weekly on the default branch when `INFINITO_CI_KUBERNETES_DATA_WEEKLY` is `true`, and on manual dispatch.
Image bumps of the HA database stack (the engine images and the `haproxy`, `sentinel` and `etcd` pins in `svc-db-*` and `svc-dcs-etcd` `meta/services.yml`) arrive through `cron-update.yml` like any other bump and pass that gate whenever it is switched on.

A role offers at most three modes in practice (swarm and kubernetes need its own stack, host needs the absence of one), so a row walks through its modes on consecutive sweeps.
The network turns on `sweep // 2` so it does not move in lockstep: with two network modes a row reaches every combination its modes can take within four sweeps when its role offers two modes, and within eight when it offers three.
Only compose and swarm rows carry the network axis; kubernetes and host rows run on `clearnet`.
Distro and
filesystem read the position like an odometer, the distro as the low digit, so
consecutive rows walk every pairing of the two pools rather than a diagonal
through it. Turning both on the position directly would cover only as many
pairings as the pools are long whenever they happen to be the same length, and
no sweep would unlock that, because the sweep shifts both by the same amount.
The architecture rotates on the position directly rather than as a third
odometer digit. Two values are coprime with both five distros and the fifteen
distro/filesystem positions, so walking it fastest still reaches every pairing,
while making it the slowest digit would hand a role with few rows one
architecture forever - and the point of the axis is that a role's own variants
split over both. Priority rows skip the
mode/network rotation entirely and take the whole cross-product at once; their
distro, filesystem and architecture walk on across those combinations, so one
priority role proves several distributions in one sweep.

Because the same variant can run several times in one sweep, the network mode
is part of what identifies a job: it is in the job label (`🌐`, `🧅` or `🌈`)
and in every artifact name. Two jobs uploading under one artifact name is a
conflict, not an overwrite. The mesh state follows it (`🚇` over the WireGuard
mesh, `🛣️` direct), then the distro, filesystem and architecture glyphs
(`🐳🧅🛣️🌀🦓🦾`), so a title says which combination died without opening the
job.

The vulnerability engine is the odometer digit above distro and filesystem, and its glyph follows the architecture glyph in the label (`🐳🧅🛣️🌀🦓🦾🔺`).

Every label carries the same seven axis glyphs in this order, whatever the
mode: a host row shows `🏠` in the network slot and `🛣️` in the mesh slot, since
it neither picks a network mode nor meshes. The role follows as the one
hieroglyph of its deepest category (`𓏛` for `web-app`), unique across
the [category tree](../../meta/categories.yml), then its name.
The deploy-time scan of `sys-ctl-hlth-runtime` then runs Syft and that engine only, plus Grype over the source-built runtimes Syft finds.
A kubernetes row draws an engine too, but no scan runs in that mode yet. The summary of its job says so, and it says as well that the drawn filesystem holds no data of a pod.
[call-vulnerability-db.yml](call-vulnerability-db.yml) downloads the Trivy, Grype and OSV databases once per day into the Actions cache and hands them to the run as the `vulnerability-db-<engine>` artifacts. The orchestrator calls it once per run, beside lint and test, and every chunk block waits for it; [call-test-deploy.yml](call-test-deploy.yml) calls it itself only when it runs standalone (`vulnerability_db_built: false`). Each deploy job restores the Grype database and the drawn engine's into `build/vulnerability-db`, which the stack and every swarm node mount read-only. A failed restore gets one more attempt with a fresh download URL, and the job fails when a database is still missing, so no deploy job downloads a database itself.
[call-test-agents-local.yml](call-test-agents-local.yml) has no engine axis and runs beside the orchestrator, so it does not reuse the run's artifacts: it pins Grype, whose database every pinned deploy reads anyway, and downloads only that database into `build/vulnerability-db` before its deploy.
For the same reason it does not deploy the run's `ci-<sha>` image: it and [call-test-agents-saas.yml](call-test-agents-saas.yml) build the image of their checkout on the runner with [build_deploy_image.sh](../../scripts/github/runner/build_deploy_image.sh) before the deploy, since a lightweight PR scope, a fork's `pull_request` run and the nightly cron build no `ci-<sha>` image, and the orchestrator's build is not ordered before them.
Under act these steps are skipped: the deploy draws its engine and refreshes the shared host directory `INFINITO_VULNERABILITY_DB_HOST_PATH`, which [workflow.sh](../../scripts/tests/deploy/act/workflow.sh) binds into the job container at the same path.
`call-test-agents-local.yml` splits the agents bundle into two rows that run side by side, because one deploy of the whole bundle does not fit into its 240 minute limit on a slow runner. [test_agents_local_parts.py](../../tests/integration/meta/workflows/test_agents_local_parts.py) fails when a role, a CLI test or two roles that need each other are in none of the rows. Two roles that do not need each other may never meet in one deploy.
`cron-images-mirror-all.yml` writes the findings of its `scan` job per image and per CVE into the job summary and the `vulnerability-findings` artifact; dispatched with `issues: false` it is a dry run that leaves the issues untouched.

### Stopping on failure

`chunk_gate` (default `true`) decides whether the chain stops at its first
failed chunk:

| Value | Behaviour |
|---|---|
| `true` | the `1️⃣ Gate` job waits for chunk 0 and a running `test-workspace`; when either failed it turns red and the remaining chunks are skipped |
| `false` | every chunk deploys and reports, [side by side](#when-chunks-run-side-by-side) when the runners hold the whole sweep; the run still ends red |

`skipped` counts as passed, so an empty chunk or a workspace test the run does not select never blocks the chain. With `chunk_gate: false` the gate is skipped; side by side no chunk waits for another one or for `test-workspace`, in line chunk 1 still starts only after chunk 0 and `test-workspace` have finished. After
fixing what broke a sweep, `resume_from_chunk` re-enters at that index instead
of re-running the green chunks. Both are inputs on `entry-manual-steer.yml`;
the other entry points take the defaults, except that a release push on `main`
(a `vX.Y.Z` tag on the pushed commit or a subject that starts with
`Release version `) runs with `chunk_gate: false`, unless the repository
variable `CI_RELEASE_SIDE_BY_SIDE` is `false`. Its batch 0 is a normal batch that
holds the priority line against the last release tag. A retrigger carries the source run's
`chunk_gate` over unless `infinito administration deploy ci trigger
--chunk-gate false` overrides it; the `i8ciallon` alias is `i8ciall` with that
override, for sweeps that should report every chunk before anyone looks.

`i8civar` is `i8ciallon` without `--strict`. A role that failed outright still
comes back by name, so the rotation re-picks its axes; a job that never reached
a verdict comes back as the exact `role#variant@mode+tor` it was given, instead
of waiting for the regular line to reach it. Use it to finish a run that was
cancelled with most of its matrix still pending.

`i8cianyon` drops the axes everywhere: `trigger --failed --any-axes` puts every
role that did not come out green (hard-failed, cancelled, aborted or still
running) and every priority entry the source run never deployed on the priority
line by bare role name, with `chunk_gate: false` like `i8cifailon`. Like any
bare priority entry, each role then runs in every variant and in every deploy
mode, network and mesh state the run offers, while distro, filesystem and
architecture rotate afresh, so a mostly cancelled run can need more chunk blocks
than [call-orchestrator.yml](call-orchestrator.yml) declares, which the planner
refuses. Green roles stay off the priority line. `--any-axes` refuses
`--strict` and `--roles-only`: the first would leave the unfinished roles out,
the second is already covered.

### Failure reports

`report-main-failures` ends every run on `main`, green or red, unless the run deploys `custom_roles`. It calls `cli.meta.ci.report_failures`, which works in two steps:

1. It opens an issue `CI failure: <role>` with the label `💥 ci-failure` for every role whose deploy failed, or comments on the open one. Every failed deploy is one row.
2. It reads the rows of all open reports back and closes a report as completed once every row is proven repaired. The closing comment links the job that proves each row. While one row lacks its proof the issue stays untouched and the job log names the open rows.

A row is proven by a deploy job on `main` that meets all of these:

- It succeeded in a newer run than the last failure of its combination. A cancelled or skipped job proves nothing.
- It ran the same role, variant, mode, network, mesh state and architecture.
- It ran on the same distro when that combination failed at least twice and always on that distro. The report and the runs the job reads count for this. The same goes for the filesystem.

The last rule misses a fault of one distro or filesystem that was seen only once, or on two different ones: a pass elsewhere closes the report, and the next failure opens a new one. The closing comment therefore names the distro and filesystem each row passed on.
The vulnerability engine is not compared, because a report does not record it.
The filesystem is the kind the matrix assigned, not the one a fallback used.
A run is newer when its id is higher. A re-run keeps its id, so a pass of a newer run counts even if the re-run failed after it.
A variant is gone when its number is past the last one. A new variant that took over the number of a removed one is not told apart.

These reports stay open, and the job log says why:

- The role or the variant no longer exists.
- Somebody else opened the issue, or somebody reopened it.
- The body or a comment of the reporting account does not read back as this program wrote it. A note above the first line is enough for that.
- GitHub does not serve the comments or does not close the issue. The job goes on with the next report.

Among the earlier runs only pushes to `main` count, because GitHub lists a pull request from the branch `main` of a fork under the same branch name.
Only the body and the comments of the account named by `--author` count.
`--history` says how many earlier runs may hold a proof. The job reads them again on every run.
The current run costs one request per 30 jobs, an earlier one per 100. With 30 earlier runs of 124 to 247 jobs, one call costs about 75 to 110 requests.
GitHub answers a full page of a large run with 502 now and then. That run is read again in pages of 30.
No earlier run is read while no report is open.
`GITHUB_TOKEN` allows 1,000 requests per hour and repository.

To see what a run on `main` would do, without writing anything:

```sh
python3 -m cli.meta.ci.report_failures --run-id <id> --repo infinito-nexus/core --author "github-actions[bot]" --history 30 --dry-run
```

## Cancellation

```mermaid
flowchart TB
    prclose["pull_request_target: closed, converted_to_draft"] --> eprcancel["entry-pr-closed-cancel-workflows.yml"]
    branchdelete["delete: branch"] --> delbranch["entry-delete-branch.yml"]
    newcommit["push (not main) / pull_request_target: opened, synchronize, reopened, ready_for_review, labeled"] --> superseded["entry-cancel-superseded.yml"]
    eprcancel -.->|"cancels concurrency group"| runningci["running entry + child workflow runs"]
    delbranch -.->|"cancels concurrency group"| runningci
    superseded -.->|"cancels via API what the group left behind"| runningci
```

The concurrency group stays the primary mechanism; it reaps within seconds of a
run being created and needs no runner. `entry-cancel-superseded.yml` is the
fallback for the case where it does not, and carries no group of its own,
because the run holding a group cannot be the run that frees it.

A workflow the entries call declares no `concurrency` of its own: its jobs then
belong to the entry's group, and the entry's `cancel-in-progress` reaches them.
`call-images-build-ci.yml` and `call-images-mirror-missing.yml` still declare
one, so a run whose only live job is theirs stays outside the entry's group and
waits for the fallback.

The `deploy` job of `call-test-deploy.yml` holds a job-level group keyed on
`matrix.artifact`, the name `artifact_slug` in `utils/github/variant/label.py`
builds from every matrix axis that tells two deployments apart, so two rows of
one run never wait for each other. The workspace, agents-local and agents-saas jobs hold the same kind of group on
their own axes. Each key ends in a scope that the repository variable
`CI_CONCURRENCY_SCOPE` sets: by default the pull request number, else the ref,
so an identical deployment from another run of the same pull request or branch
queues behind it (`queue: max`) while other pull requests and branches run in
parallel; `repo` serializes it across all of them. The number matters for
`pull_request_target`, whose ref is always `refs/heads/main`, so fork pull
requests would otherwise share one group with `main`. A cancel removes a
queued one.

On `pull_request` and `pull_request_target` the deploy and workspace matrices
run `fail-fast`: the first failed row cancels its siblings in that matrix. Push
and manual runs keep every row.

A job that runs after a failed `needs` guards its `if:` with `!cancelled()`, not
`always()`, so a cancel stops it. Only `done` and `report-main-failures` keep
`always()`: they report the cancelled run. Enforced by
[test_workflow_cancellable_jobs_no_always.py](../../tests/lint/repository/test_workflow_cancellable_jobs_no_always.py).

## Scheduled and standalone

```mermaid
flowchart TB
    daily["schedule: daily 00:00 UTC"] --> mirrorall["cron-images-mirror-all.yml"]
    daily --> stale["cron-cleanup-stale.yml"]
    daily --> relhighest["cron-release-highest.yml"]
    daily --> licensedate["cron-license-change-date.yml"]
    licensedate -.->|"opens update/license-change-date-*"| greenmerge
    daily -- "rolling pins" --> updatewf
    weekly["schedule: weekly Sat 00:00 UTC"] --> updatewf["cron-update.yml"]
    weekly --> cleanupci["cron-images-cleanup-ci.yml"]
    weeklymon["schedule: weekly Mon 00:00 UTC"] --> scorecard["cron-security-scorecard.yml"]
    nightly["schedule: daily 02:30 UTC (INFINITO_CI_SWARM_DATA_NIGHTLY)"] --> cronswarm["cron-test-swarm-data.yml"]
    cronswarm --> callswarm["call-test-swarm-data.yml"]
    weeklysun["schedule: weekly Sun 02:30 UTC (INFINITO_CI_KUBERNETES_DATA_WEEKLY)"] --> cronk3s["cron-test-kubernetes-data.yml"]
    cronk3s --> callk3s["call-test-kubernetes-data.yml"]
    branchprot["branch_protection_rule"] --> scorecard
    pushmain["push: main"] --> updatewf
    prtarget["pull_request_target: opened, reopened"] --> depclose["entry-pr-open-dependabot-close.yml"]
    prtarget --> branchname["entry-pr-open-branch-name.yml"]
    prready["pull_request_target: ready_for_review"] --> branchname
    prtarget --> conflict["entry-pr-change-conflict-notice.yml"]
    prsync["pull_request_target: synchronize"] --> conflict
    pushmain --> conflict
    prdone["workflow_run: 🔀 Pull Request completed"] -->|"success on update/*, dependabot/*"| greenmerge["entry-pr-green-update-merge.yml"]
    prdone -->|"failure on the base-merged assertion"| basemerge["entry-pr-red-base-merge.yml"]
    basemerge -.->|"update-branch fires synchronize"| eprcagain["entry-pr-change-orchestrate.yml"]

    relhighest -.->|"gh workflow run"| relver["call-release-version.yml"]
    relver --> imgbuildci["call-images-build-ci.yml"]
    manual["workflow_dispatch"] --> mirrorcleanup["entry-manual-mirror-cleanup.yml"]
```

Also manually dispatchable: `cron-images-mirror-all.yml`, `cron-images-cleanup-ci.yml`,
`cron-cleanup-stale.yml`, `cron-update.yml`, `cron-release-highest.yml`, `cron-license-change-date.yml`, `cron-test-swarm-data.yml`, `cron-test-kubernetes-data.yml`, `call-release-version.yml`,
`call-lint.yml`, `call-test.yml`, `call-test-dns.yml`,
`call-test-workspace.yml`, `call-test-runner-smoke.yml`.
