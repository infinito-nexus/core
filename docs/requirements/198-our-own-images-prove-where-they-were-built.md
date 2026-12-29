# 198 - Our Own Images Prove Where They Were Built

## User Story

As an administrator, I want Infinito.Nexus to take in a new version of one of our own images only after it has checked that the release job of its repository built it, so that my server runs exactly the image that was tested and released.

## Context (2026-12-25)

- Core uses these images of our own: `csp-checker`, `fedi-chess`, `port-ui`, `matomo-bootstrap`, `universal-logout`, `meta` and `quality`.
- The version of `quality` stands in [`compose.yml`](../../compose.yml) and already carries its digest. The other versions stand in `meta/services.yml` of the roles and are renewed by [`cli/contributing/update/docker`](../../cli/contributing/update/docker/__main__.py).
- GitHub can attest for a public repository which workflow built an image. The attestation is bound to the digest of the image.

## Decisions

Decisions 1 and 2: operator, card `1b9f8ff699b28492` of 2026-12-25.
Decisions 3 to 5: proposal of the implementing agent.

1. **It starts after the next core release.** Nothing in the release waits for it. Not chosen: before the release.
2. **Our own images first.** Not chosen: the images of other projects in the same step. They are a requirement of their own, right after this one.
3. **One check at the entrance.** The update job checks the origin when a new version enters core and writes the digest beside the version. A deployment pulls by this digest. Not chosen: a check on every server at every deployment, because it needs an answer of GitHub during the deployment, and a server that is only reachable over Tor cannot ask.
4. **The attestations of GitHub.** The release workflow calls `actions/attest-build-provenance`, core checks with `gh attestation verify`. Not chosen: a signing key of our own, because it would be one more secret to store and to renew.
5. **The signer is named, not only the repository.** The check asks for the repository, its release workflow, and a run on `main` or on a version tag on a machine of GitHub.

## Acceptance Criteria

### Release Jobs

- [ ] The release workflow of each repository in the context attests the digest it pushed.
- [ ] Only the job that pushes the image holds `id-token: write` and `attestations: write`.
- [ ] The attestation names the image by digest, never by label.
- [ ] `gh attestation verify oci://IMAGE@DIGEST --repo REPOSITORY --signer-workflow WORKFLOW --deny-self-hosted-runners` succeeds for the newest version of each image.

### Entrance of Core

- [ ] One table in core holds for each image the expected repository, release workflow and source ref.
- [ ] `cli/contributing/update/docker` checks every new version of an image in that table before it writes it.
- [ ] A version without an attestation changes no file.
- [ ] A version attested by another workflow, from another branch or from a self-hosted machine changes no file.
- [ ] A refused version is reported with image, version and reason, and the updates of all other images go on.
- [ ] No answer from GitHub counts as "not checked" and changes no file.
- [ ] The digest stands beside the version in `meta/services.yml`, for `quality` in `compose.yml`, and one change always writes both.
- [ ] A new version of `quality` passes the same check before it enters `compose.yml`.
- [ ] A lint fails when an image of the table has a version without a digest.

### Deployment

- [ ] Compose renders `IMAGE:VERSION@DIGEST` for the images that a role deploys.
- [ ] Swarm renders `IMAGE:VERSION@DIGEST` for the images that a role deploys.
- [ ] The digest names the index of all platforms, so that a server with another processor starts as well.
- [ ] An inventory that sets its own version for such an image names its own digest or clears it; a mix of a foreign version and our digest stops the deployment with the name of the setting.

### Tests

- [ ] Unit: the entrance check against recorded answers: right origin, no attestation, other workflow, other branch, self-hosted machine, no answer from GitHub.
- [ ] Integration: the update job against a registry with two versions, one of them without an attestation; only the other one arrives.
- [ ] E2E: a deployment in compose and one in swarm pull each image of the table that a role deploys by its digest.

## Open Points

- Order of work: first the release jobs, then one release per image, then the check in core. The other way round no update would pass.
- The release jobs live in the repositories of the images; each needs its own pull request there.
- An image from a private repository stays out: GitHub offers attestations for private repositories only in some plans.

## Cross-linking

- Issue: opened with this document.
- Pull request: to be named by the implementing change.
