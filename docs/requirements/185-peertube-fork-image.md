# 185 - PeerTube from a Fork Image

**Status: proposal.** An agent wrote this document together with its implementation. No operator decision covers it yet, and nothing here overrides one.

## User Story

As an operator, I want to run PeerTube from a fork that I name in the inventory, as a published image or as a build from an address and a commit, so that my instance gets a feature upstream has not released yet, while every other instance keeps the pinned upstream image.

## Context (2026-12-24)

- [web-app-peertube](../../roles/web-app-peertube/) deploys `chocobozzz/peertube:v9.0.1`. `services.peertube.image` and `services.peertube.version` already override the image name and tag, but three parts of the role assume the upstream image behind them.
- The deploy fails when the database does not end at the migration of the upstream release ([peertube_upgrade.py](../../roles/web-app-peertube/filter_plugins/peertube_upgrade.py)). A fork that adds a migration ends at a higher one, so its first deploy migrates the data and then stops.
- The web client lives in the `peertube_assets` volume, which Docker seeds once. The role reseeds it when the release changes. A fork of the same release keeps the upstream client, so its new pages never appear.
- The role has no way to build an image from a repository. Other roles build from the checkout that [svc-stack](../../roles/svc-stack/) makes from `services.stack.checkout`.
- The first use is a fork that stores several audio tracks per video. Its `PUT /api/v1/videos/<id>/audio-tracks/<language>` carries a whole audio file, and the proxy limits that path to `services.peertube.upload.api_max_size`, 6 MB.
- PeerTube is licensed under the AGPL-3.0. Whoever runs a modified version has to offer its source to the users of the instance.

## Decisions

Decisions 1 and 2 restate the task text. The others are proposals of the implementing agent.

1. **Two ways lead to a fork: an image name with a tag, or a build from an address and a commit** (task text).
2. **The default stays `chocobozzz/peertube` at the pinned version, and nothing changes for existing inventories** (task text).
3. **A build takes a full commit id, never a branch, a tag or a short id.** Only the full id names the same source on every deploy.
4. **`services.peertube.custom` switches to the build.** The switch, the address and the commit have to agree. Half a configuration stops the deploy instead of falling back to the upstream image.
5. **The address is `https://` without credentials, or `file://` for a checkout on the stack host.** An address with a password would end up in logs and in the git configuration of the checkout.
6. **`services.peertube.version` names the upstream release the fork is based on.** The upgrade path picks its migration scripts by that release.
7. **A fork that adds migrations names its last one in `services.peertube.fork.migration_version`.** The role cannot read it from an image before it starts.
8. **Data that carries migrations of a fork does not move to an image without them.** PeerTube runs only migrations above the recorded number, so upstream would skip its own lower ones without an error.
9. **Both ways work in Compose and in Swarm mode.** In Swarm mode the stack host builds and the registry of the swarm distributes the image, as for every other image the platform builds.
10. **The source offer of the AGPL is documented, not automated.** PeerTube has no setting for a source address, and the role manages none of the texts of the instance.
11. **Every instance gets the location for audio track uploads.** The upstream image does not know the path and answers it with an error, so a switch would only add a second state of the vhost to test.
12. **The host records a fork before its server starts.** The server migrates the data on its start, and a deploy that stops after that has to leave a trace for the next one.
13. **A mirror of the upstream image is the upstream image.** An image whose name ends with `/chocobozzz/peertube` holds the same release, wherever it is pulled from.

## Out of Scope

- Private repositories that need credentials.
- Pinning what the Dockerfile of the fork downloads: its base image tag and its distribution and npm packages.
- The code of the fork.

## Acceptance Criteria

### Default

- [ ] `make test-unit-python` proves that the compose service of an inventory without fork keys runs the upstream image without a build or a pull policy, and that a fork changes no other key of that service, in Compose and in Swarm mode.
- [ ] `make test-unit-python` proves that a deploy without fork keys clones no repository.
- [ ] `make test-unit-python` proves that a deploy of the upstream image writes the same `peertube.release` file as before this requirement.
- [ ] `make test-unit-python` proves that a mirror of the upstream image is recorded like the upstream image.

### Image of a fork

- [ ] `make test-unit-python` proves that `services.peertube.image` and `services.peertube.version` render as the image of the compose service, without a build section.
- [ ] `make test-unit-python` proves that a tag that names no upstream release is refused and that the message names `services.peertube.version`.

### Build from a commit

- [ ] `make test-unit-python` proves that `custom`, `fork.repository` and `fork.commit` render a build section with the checkout as context and the Dockerfile that `PEERTUBE_DOCKERFILE` names.
- [ ] `make test-unit-python` proves that the checkout gets exactly the configured address and commit.
- [ ] `make test-unit-python` proves that another commit renders another compose file, and that the image carries its commit as a label.
- [ ] `make test-unit-python` proves that a value with whitespace is refused, and that `services.stack.checkout` cannot name another source than the fork keys.
- [ ] `make test-unit-python` proves that each of these stops the deploy with a message naming the key: a missing address, a missing commit, a branch, a tag, a short commit id, an address or commit without `custom`, and an address of another scheme.
- [ ] `make test-unit-python` proves that an address with credentials is refused and that the message does not repeat them.

### Upgrades

- [ ] `make test-unit-python` proves that data at `fork.migration_version` deploys, and that data above it is refused.
- [ ] `make test-unit-python` proves that a `fork.migration_version` below the migration of the upstream release is refused.
- [ ] `make test-unit-python` proves that the client assets are reseeded when the image changes at the same release: upstream to fork, fork to upstream, and commit to commit.
- [ ] `make test-unit-python` proves that a second deploy of the same fork reseeds nothing.
- [ ] `make test-unit-python` proves that data with migrations of a fork is refused by an image that declares none.
- [ ] `make test-unit-python` proves that the same holds after a fork deploy that stopped halfway, with and without `fork.migration_version`, and when the database cannot be read.
- [ ] `make test-unit-python` proves that a fork may declare the last migration of its new upstream release.
- [ ] `make test-unit-python` proves that the deploy after one that stopped halfway reseeds the client assets, for the fork and for the upstream image.

### Proxy

- [ ] `make test-unit-python` proves that nginx picks a location with the size limit of the video upload and without request buffering for `/api/v1/videos/<id>/audio-tracks/<language>`.
- [ ] `make test-unit-python` proves that every other video path keeps the location it had.
- [ ] `make test-unit-python` proves that the audio track location passes only `PUT`, `DELETE` and `OPTIONS`.

### Documentation

- [ ] `npx markdownlint-cli2` passes for the README of the role, which shows one inventory example per way, the limits of a build and the source offer of the AGPL.

### Deploy

- [ ] `make compose-deploy` with the audio track fork as a build finds the production Dockerfile in the checkout, ends without a failed task, and `/api/v1/config` answers with the version of the fork.
- [ ] The Playwright suite of the role passes against the default image and against the fork.

## Tests

- **Unit:** the filters of the role, the guard conditions, the rendered compose service and the rendered proxy locations.
- **Integration:** the existing suites over all roles, which check declared repositories, checkouts, image lookups and compose templates.
- **End to end:** the Playwright suite of the role, once per image.
