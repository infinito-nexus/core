# Release 🚀

Contributor guidance for cutting a tagged release of Infinito.Nexus.
For local-deploy and edit/redeploy guidance see [deploy.md](deploy.md).
For commit-message conventions see [commit.md](../artefact/git/commit.md).

## Versioning 🔢

Release tags follow [Semantic Versioning](https://semver.org/) with a leading `v`: `v<MAJOR>.<MINOR>.<PATCH>` (for example `v7.0.0`).

| Component | Bump when |
|---|---|
| `MAJOR` | A change is incompatible with prior inventories, on-disk role-meta layout, deploy CLI, or stored runtime state. |
| `MINOR` | New roles, new CLI surfaces, or a non-breaking schema extension lands. |
| `PATCH` | Bug fixes, doc fixes, or test-only changes that do not move public surface. |

Pre-release suffixes (`-rc1`, `-alpha2`, `+build.5`) MAY be appended; the archive CLI preserves them in archived filenames.

## Active Window vs. Archive 🗂️

[CHANGELOG.md](../../../CHANGELOG.md) at the repository root holds the most recent releases inline.
Older releases live one-file-per-version under [docs/changelog/](../../changelog/), linked from the `## Older Releases` section at the bottom of the active changelog.

The active window has a default retention of 7 entries.
A higher count is fine for short bursts of releases, but the active changelog SHOULD stay short enough that scrolling it is cheap.

## Cutting a Release ✂️

1. Update [CHANGELOG.md](../../../CHANGELOG.md): prepend a new `## [<version>] - <YYYY-MM-DD>` section with the change set, written in the same style as the existing entries.
   The entry MUST open with one sentence and MUST NOT show more than 25 points, because `pkgmgr` refuses to tag a longer one; the full list then goes to `docs/changelog/details/<version>.md`, which the entry MUST link.
   Its list `Changed` MUST name every pin that changed since the last release tag, with the role and the new version. [test_changelog_version_jumps.py](../../../tests/lint/repository/documentation/test_changelog_version_jumps.py) compares every entry with the pins and prints the lines that are missing.
   When the release ships package metadata, also update [packaging/debian/changelog](../../../packaging/debian/changelog) and the `%changelog` section of [packaging/fedora/infinito-nexus.spec](../../../packaging/fedora/infinito-nexus.spec) with the corresponding entries.
2. Trim [CHANGELOG.md](../../../CHANGELOG.md) and mirror its kept entries into the package changelogs:

   ```bash
   python -m cli.contributing.changelog.archive
   ```

   The CLI keeps the most recent 7 entries (override with `--keep N`) and processes each of the following files:

   - [CHANGELOG.md](../../../CHANGELOG.md) is trimmed; every older entry is written to its own file under [docs/changelog/](../../changelog/) named `<padded-semver>-<release-date>.md`, and the `## Older Releases` index at the bottom of the active changelog is rebuilt from the archive directory listing so it never drifts away from what is on disk.
   - [packaging/debian/changelog](../../../packaging/debian/changelog) and the `%changelog` section of [packaging/fedora/infinito-nexus.spec](../../../packaging/fedora/infinito-nexus.spec) are regenerated from the kept CHANGELOG.md entries, with a trailing notice that points at [docs.infinito.nexus](https://docs.infinito.nexus/) for further releases and a plain-text list of the archived versions and their dates (no links).

   Pass `--dry-run` to preview without writing.
3. Run `make test` locally and confirm everything is green.
4. Open a pull request with the changelog and any archive additions, because `main` takes changes only through pull requests.
5. Merge it with a merge commit whose subject is `Release version <MAJOR>.<MINOR>.<PATCH>`, for example with `gh pr merge --merge --subject`. A push to `main` whose head commit carries that subject cancels the running `main` pipeline and starts every batch at once, as long as the last row still gets a runner inside the queue window, see `CI_RELEASE_SIDE_BY_SIDE` in [configuration.md](../tools/github/actions/configuration.md). [test_release_tag_commit_subject.py](../../../tests/integration/meta/workflows/test_release_tag_commit_subject.py) fails for every tag from `v13.0.0` on that sits on another subject.
6. Wait until the job `🏁 Finish pipeline` of that commit is green. A job that failed for a reason outside the code is repeated. A repair comes as a further pull request, merged with the same subject, and this step starts again for its merge commit: a public version tag cannot move.
7. Tag that green merge commit with a signed tag `v<MAJOR>.<MINOR>.<PATCH>` and the message `Release version <MAJOR>.<MINOR>.<PATCH>`, and push the tag outside the sandbox.
8. Start [cron-release-highest.yml](../../../.github/workflows/cron-release-highest.yml) by hand, or wait for its nightly run.

## CI on Tag Push 🤖

Two CI workflows publish the images of a `v*` tag:

| Workflow | Purpose |
|---|---|
| [call-release-version.yml](../../../.github/workflows/call-release-version.yml) | Runs after the green pipeline of a release push that carries its tag already, else when the workflow below starts it: backfills CI images for the version tag if missing, retags them to release tags, publishes the version-specific image set, and advances the `latest` floating tag when the version is the highest one. |
| [cron-release-highest.yml](../../../.github/workflows/cron-release-highest.yml) | Runs every night: starts the first workflow for the highest tag whose images are missing, but only when the whole pipeline of the tagged commit was green. |

Both leave out a tag that stands in the repository variable `WITHDRAWN_RELEASE_TAGS`, see [configuration.md](../tools/github/actions/configuration.md).

Both run from the trusted workflow ref and check out the version tag for the actual build payload, so the release artefacts match the tagged commit byte-for-byte.

## Idempotence 🔁

The archive CLI is byte-idempotent.
Re-running it on an already-processed tree leaves every file unchanged: CHANGELOG.md is rewritten only when its target content differs from disk, the per-release archive files are never overwritten, and the package changelogs are only rewritten when the regenerated content differs from disk.
This makes it safe to run from a pre-commit hook, a release script, or by hand without keeping track of state.

## Related Pages 🔗

- [docs/changelog/README.md](../../changelog/README.md) describes the archive directory layout.
- [pipeline.md](../artefact/git/pipeline.md) covers the broader CI orchestrator that hands off to the release workflows.
