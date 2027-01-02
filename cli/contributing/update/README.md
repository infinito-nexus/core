# Update 🔄

Repository-side version maintenance: scan role configuration files for declared upstream versions and bump them in lockstep with new releases.

## Scope

Every role-scoped updater (`docker`, `source`, `pip`, `repository`, `opentofu`) and the addon check skip a role whose [lifecycle](../../../docs/contributing/design/role/services/lifecycle.md) status lacks the `version-update` action in [meta/lifecycle.yml](../../../meta/lifecycle.yml): no update PR is opened for it and no external test warns about its pins.

## Docker images

`python -m cli.contributing.update.docker --pins fixed` bumps the semver `version:` of every `image` in `roles/*/meta/services.yml`; with `--compose` it bumps the tag of every `image:` literal in the compose files instead, under the same version policy (same depth and flavor, release groups held per file, `# nocheck: docker-version` above `image:` freezes a pin).

A compose file is recognized by its content, not its name: a tracked `.yml` or `.yaml` file whose top level holds a `services` mapping with at least one `image` string. An `image:` that interpolates a variable, carries no tag or is pinned by digest is left alone. Three kinds of file never reach the compose updater:

- Jinja templates (`*.j2`): role templates render `image:` from the `meta/services.yml` pins the role updater owns.
- Fixtures under `tests/`: their pins are test input, not a deployment.
- Files named like a Dependabot `docker-compose` manifest (`compose.yml`, `compose.yaml`, `docker-compose.yml`, `docker-compose.yaml`): Dependabot already bumps them, so a second updater would open a second PR for the same pin.

`roles/*/meta/services.yml` holds no top-level `services` mapping, so no pin is updated by both updaters. The `update-compose-image-versions` job of `.github/workflows/cron-update.yml` opens one PR for all compose files on its own `update/compose-image-versions-` branch, and `scripts/github/update/open/pr.sh` skips it while an open PR on that prefix carries the same change.

## Repository refs

`python -m cli.contributing.update.repository --pins fixed` bumps every `ref:` that sits next to a `repository:` in `roles/*/meta/services.yml` or `roles/*/meta/addons/*.yml`, at any depth, an addon's `config` included:

| `ref:`                 | Moves to                                    | Reads                                        |
| ---------------------- | ------------------------------------------- | -------------------------------------------- |
| semver, e.g. `v0.8.5`  | the latest tag of the same depth and flavor | `git ls-remote --tags <repository>`          |
| full 40-hex commit SHA | the newest release tag that contains it     | `git ls-remote --tags`, treeless `git fetch` |
| same, no such release  | the tip of the default branch               | `git ls-remote <repository> HEAD`            |

A branch name and a short SHA stay as they are. `# nocheck: repository-version` on the line above `ref:` freezes a pin; a commit declared `# nocheck: rolling` moves only in the rolling run, and drops the marker in the rewrite that moves it to a release, so the fixed run owns it from then on. Each repository is queried once per run and lookup, and a failed query leaves its pins untouched. The `update-repository-refs` job of `.github/workflows/cron-update.yml` opens one PR per changed role, and `tests/external/update/repository/` warns about pending bumps and fails on a commit SHA that a release tag already contains. A pin newer than the newest release keeps following the tip, so no pin moves back to an older release.

Every update PR carries the label `⬆️ update` and one of `🔴 major`, `🟡 minor` or `🟢 patch`: the highest step among its changed versions, read by [level.py](../../../utils/update/level.py). A change that is no number step (a commit SHA, a SHA moving to a tag) counts as `🔴 major`. A sha256 digest swapped in the same hunk as a version step takes that step's level; a digest changed or dropped on its own counts as `🔴 major`. A PR of the rolling run carries `🌀 rolling` instead of a level, see [Rolling pins](#rolling-pins).

## Rolling pins

A pin whose upstream moves it under the same value is rolling: a branch `ref:` (also one named like a release under `ref_kind: branch`), a commit that follows the default branch's tip, an image tag such as `latest` or `stable`. A release-numbered `ref:` that its own `update:` source writes is not rolling, even on a branch named after the release: it moves in the fixed run together with the other pins of that source. It is declared with `# nocheck: rolling -- <reason>` on the pin's line or the line above, see [suppression.md](../../../docs/contributing/actions/testing/suppression.md). [rolling.py](../../../utils/update/rolling.py) holds the marker and the run modes, [inventory.py](../../../utils/update/inventory.py) lists every pin of the four kinds (repository ref, image `version`, compose `image:` literal, `update:` source).

The `docker`, `repository` and `source` updaters take a required `--pins fixed|rolling`; the shims under `scripts/github/update/` pass it from the environment variable `UPDATE_PINS` and abort without it. `fixed` skips every declared pin, `rolling` moves declared pins only. `.github/workflows/cron-update.yml` sets `UPDATE_PINS` once for the run: `rolling` for the daily `0 0 * * *` schedule, `fixed` for the weekly `0 0 * * 6` schedule, a push and a manual dispatch. The jobs whose updater knows no rolling pin (pip, OpenTofu, collections, custom roles, Ubuntu mirrors, runner labels) are skipped on the daily schedule. `scripts/github/update/open/pr.sh` labels a PR of the rolling run `⬆️ update` plus `🌀 rolling` and no level, so the patch-only merge never takes it. It names that PR's branch `<prefix>-rolling-…` and adopts an open PR as a duplicate only from the run's own mode, so a fixed proposal never takes over a rolling PR or its label. The Docker updater moves the images of one release group (one role or compose file, one version) only when all of them share a mode; a group spanning both is withheld from both runs with a warning.

`tests/lint/repository/test_rolling_pins_declared.py` fails offline on a rolling pin without the marker or its reason. `tests/external/update/rolling/` fails once the upstream of a declared pin publishes semver tags: the pin then belongs on a release. A tag naming a commit build, such as `sha-7883e13`, is no release, and a declared commit counts only a release that contains it.

## OpenTofu provider pins

`python -m cli.contributing.update.opentofu` reads every `versions.tf.json` under `roles/*/files/opentofu/`. Each provider there is pinned to an exact version. The updater asks the OpenTofu registry for the newest release that is no pre-release and sets that version in every file that pins the provider, so all roots of a tag share one version per provider. `--dry-run` lists the bumps and writes nothing.

The lock files then follow the pins. For every root whose pins changed, the updater downloads the OpenTofu that the role's `meta/services.yml` pins for the architecture of the machine it runs on (`opentofu_version`, fetched from `opentofu_url_<arch>` and checked against `opentofu_sha256_<arch>`) and runs `tofu providers lock` once, with one `-platform` per entry of `opentofu_platforms`. It goes through `files/shell/opentofu/build.sh lock`, which stages a root the same way the runner image build does.

`scripts/github/update/opentofu_pins.sh` runs it, and the `update-opentofu-pins` job of `.github/workflows/cron-update.yml` opens one PR per changed role. The runner image build of that PR inits and validates every root offline, so a bump that breaks a root fails there. `tests/external/update/opentofu/` warns about pending bumps.

## Ubuntu mirrors

`python -m cli.contributing.update.mirrors` keeps two lists of Ubuntu mirrors: [ubuntu.txt](../../../meta/mirrors/ubuntu.txt) for amd64, [ubuntu-ports.txt](../../../meta/mirrors/ubuntu-ports.txt) for arm64. The first line is the archive of Ubuntu itself and never changes. Every other line names a mirror and the country it serves; to serve another country, add a line with any mirror of it. A mirror stays while Launchpad lists it as official for its country, its `-updates` pocket is at most 24 hours behind the archive and it delivers at least a quarter of what the fastest mirror of the country does. Otherwise that fastest one takes its line; when none answers, the line stays as it is. The `update-apt-mirrors` job of `.github/workflows/cron-update.yml` opens the PR once a week, and `tests/external/repository/test_apt_ubuntu_mirrors.py` checks the lists between two runs.

## Official roles

`python -m cli.contributing.update.custom_roles` bumps every role [official_roles.yml](../../../meta/official_roles.yml) lists: its top-level `version` moves to the newest release tag `vX.Y.Z` or `X.Y.Z` of its repository (`git ls-remote --tags`), and `commit` to the commit that tag peels to. A moving tag such as `latest` and a prerelease are never picked, a pin is never moved backwards, and a failed query leaves its pin untouched. The `update-custom-roles` job of `.github/workflows/cron-update.yml` opens the PR; the registry itself is described in [deploy.md](../../../docs/administration/deploy.md).

## Declared version sources

A pin the Docker updater (`image` + `version`) and the repository updater
(`repository` + `ref`) do not reach names its upstream next to itself:

```yaml
stalwart:
  webui_version: "v1.0.5"
  update:
    key: webui_version
    type: git_tags
    repository: https://github.com/stalwartlabs/webui.git
```

`key` names the pinned key and defaults to `version`; an entity with several
pins declares a list of such blocks. A pin below the entity is named by its
path, a list item by its index: `upstream.version`,
`upgrade.bridges.0.version`. An `image` + `version` pin that declares a
source for `version` is bumped from that source alone, the Docker updater skips
it. Types:

| `type`          | Fields                | Reads                                  |
| --------------- | --------------------- | -------------------------------------- |
| `git_tags`      | `repository`          | `git ls-remote --tags`                  |
| `registry_tags` | `image`               | the registry's v2 tag list             |
| `npm`           | `package`             | the npm registry                       |
| `pypi`          | `package`             | the releases on PyPI, yanked ones left out |
| `http_regex`    | `url`, `pattern`      | the first capture group of each match  |
| `script`        | `path`                | a role-local script printing versions  |
| `release_commit` | `repository`, `template` | the commits of the release tags      |

`match` keeps only the versions carrying that prefix (and filters server-side
on Docker Hub), `strip: true` removes it again so a pin without the upstream's
`v` stays without it.

A pin whose asset is fetched by digest names its companion checksum beside the
type (`checksum_key`, `checksum_url`), see
[checksum.py](../../../utils/update/checksum.py).

A bump rewrites the pin and its checksum, nothing else. A text beside the pin
that needs the version reads it from the pin through `lookup('config', ...)`;
one that repeats it fails
`tests/lint/ansible/services/test_version_keys.py`.

`release_commit` follows an upstream that names its images after commits only.
`template` says how, with `{commit}` for the commit. The pin moves to the commit
of the newest release above the one it names, and only when the image has that
tag for every entry of `architecture_tags`. A pin on a commit that is no release
stays and is reported on stderr:

```yaml
speech:
  image: ghcr.io/ggml-org/whisper.cpp
  version: main-d1be6fde11ac6e0407606b4e42fe72d34add8037
  update:
    type: release_commit
    repository: https://github.com/ggml-org/whisper.cpp.git
    template: "main-{commit}"
```

A `repository` + `ref` pin that declares a source with `key: ref` is bumped
from that source alone, the repository updater skips it. A bump to a name the
repository lists as neither branch nor tag
(`git ls-remote <repository> refs/heads/<ref> refs/tags/<ref>`), or one that
lookup cannot confirm, is withheld and reported on stderr.

An `http_regex` source with a `template` fills it with the pattern's named
groups instead of taking the first group, for a tag built from several upstream
values:

```yaml
freeswitch:
  version: "v1.10.12-v3.0.23"
  update:
    type: http_regex
    url: https://raw.githubusercontent.com/bigbluebutton/docker/main/repos/tags
    pattern: 'repos/bigbluebutton (?P<bbb>v[0-9.]+)\nrepos/freeswitch (?P<freeswitch>v[0-9.]+)'
    template: "{freeswitch}-{bbb}"
```

A templated pin moves when the assembled value changes, its suffix included, and never to an older version.

`url` takes a list when the values live in several documents. Their bodies are
searched as one text, in the listed order. Every document is fetched once per
run, so all pins that read it resolve against the same snapshot.

Except for `release_commit`, the pinned value is a semver such as `v1.0.5`,
`26.04.4.2.1` or `2.4.0p32`. A
moving tag behind an `update:` block, or as the `version` of a monitored addon,
fails `tests/lint/ansible/services/test_version_keys.py`.

An addon pins its version at the root of `meta/addons/<id>.yml` and declares
the same fields in its `update:` block, beside `monitored`, `catalog` and
`upstream_id`:

```yaml
version: "9.15.7"
update:
  type: http_regex
  url: https://maven.xwiki.org/releases/org/xwiki/contrib/ldap/ldap-authenticator/maven-metadata.xml
  pattern: '<version>([0-9][0-9.]*)</version>'
```

A monitored addon of the `github-releases` catalog omits `type`. Its
`upstream_id` is the `owner/repository` whose tags are its versions:

```yaml
version: "v10.2.1"
update:
  monitored: true
  catalog: github-releases
  upstream_id: ONLYOFFICE/onlyoffice-nextcloud
```

An addon's `config.archive` stays a literal URL that carries the pinned version:

```yaml
config:
  archive: "https://github.com/ONLYOFFICE/onlyoffice-nextcloud/releases/download/v10.2.1/onlyoffice.tar.gz"
```

The updater rewrites both lines together. A URL that does not carry the pin
fails `tests/lint/ansible/services/test_version_keys.py`.

Run `python -m cli.contributing.update.source --pins fixed --dry-run` to list pending bumps;
the `update-version-sources` job of `.github/workflows/cron-update.yml` opens
the PRs, and `tests/external/update/source/` warns about them.

## Lagging pull requests

`python -m cli.contributing.update.branch --repo <owner/name> inspect|update|comment`
backs `.github/workflows/entry-pr-red-base-merge.yml`: `inspect` judges a failed
`🔀 Pull Request` run, `update` merges the base into the pull request through
`update-branch`, `comment` writes the one sticky comment that reports the
outcome. See
[configuration.md](../../../docs/contributing/tools/github/actions/configuration.md#ci_enable_auto_base_merge-).

## Proven pull requests

`python -m cli.contributing.update.merge` decides in
`.github/workflows/entry-pr-green-update-merge.yml` whether an update PR merges
itself. Beside author, pushes, checks and deployed roles it reads the commits
the head adds to the default branch and refuses a merge commit that brings in a
commit the default branch does not hold.
`python -m cli.contributing.update.land --repo <owner/name> --pr <number> --sha <head>`
then reads the PR once more and merges it only while it targets the default
branch.

## Superseded pull requests

`python -m cli.contributing.update.supersede --repo <owner/name> --pr <number>`
runs in `.github/workflows/entry-pr-green-update-merge.yml` after the merger
merged an update PR. It closes, with a comment, every older open PR the same
bot opened from this repository on the same branch stream (the head branch
without its `-<YYYYMMDD>-<fingerprint>` suffix) once GitHub reports it as
conflicting. A PR that still merges cleanly, or whose mergeability GitHub has
not settled, stays open.

## App credentials

`python -m cli.contributing.update.apps --repo infinito-nexus/core --updater-slug infinito-nexus-updater --translate-slug infinito-nexus-translator --merge-slug infinito-nexus-merger --downloads ~/Downloads`
reads what is already set up through `gh`, prints a checklist and walks the
operator through the missing items only, then prints the checklist again.
It names each menu entry to click, waits for Enter after every browser step,
checks the result through the API and offers the `.pem` that appeared in
`--downloads` during that step. It covers the `updater` and `auto-merge`
environments restricted to `main`, the updater, translation and merge App keys
and installations, the update-branch ruleset, the hour after the updater key
rotation (exit code 75 until then), the deletion of older update branches and
the merge App on the `Main` bypass list. Keys go to `gh` on stdin and are never
printed; a stored updater key is kept unless `--rotate-updater` is given, it
predates the translation App's key, or one of `BOT_APP_CLIENT_ID` and
`BOT_APP_PRIVATE_KEY` is missing; the last two rotate it on its own.
`--prove <app>` proves an installation with a key of that App you hold and
writes no secret. See
[secrets.md](../../../docs/contributing/tools/github/actions/secrets.md).
