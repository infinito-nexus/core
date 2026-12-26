# Security Policy

You MUST report security issues privately.

## Report a Vulnerability

You MUST NOT open a public issue or pull request for a security problem.

Send a private report that includes:

- a short description of the issue
- the affected role, app, or component
- reproduction steps or a proof of concept
- the expected impact or severity
- any logs, screenshots, or traces that help explain the issue
- your preferred contact method for follow-up

## Security Contacts

- GitHub: [private vulnerability report](https://github.com/infinito-nexus/core/security/advisories/new)
- Matrix: @kevinveenbirkenbach:infinito.nexus
- Email: [kevinveenbirkenbach@infinito.nexus](mailto:kevinveenbirkenbach@infinito.nexus)
- Phone: [+49 178 179 8023](tel:+491781798023)

You SHOULD use GitHub or the phone when an attacker may control the servers of the project, because Matrix and email can depend on them.

For general help and non-security requests, see [SUPPORT.md](SUPPORT.md).

## Supported Versions 🧭

- Fixes ship in the newest release only, security fixes included.
- An older release gets no update of its own and can hold known vulnerabilities.
- You SHOULD update to the newest release.
- A role with the lifecycle `eol` is not maintained in any release, and bots raise no versions for a `deprecated` role, see [lifecycle.md](docs/contributing/design/role/services/lifecycle.md).
- No release has an end date for its support yet, and no period is promised.

## Security Updates 🔄

- A security fix ships in a normal release, together with other changes.
- [CHANGELOG.md](CHANGELOG.md) lists the changes of the recent releases, and [changelog](docs/changelog/README.md) holds the older ones.
- There is no separate channel for security news yet.

## Parts List of an Image (SBOM) 📦

- No parts list is published with the images of a release yet.
- `make test-security` writes parts lists of the upstream images that the project mirrors to `build/security/sbom` in your checkout, see [README.md](cli/contributing/security/README.md).

## Proposed Targets 📝

Every line of this table is a proposal.
None of them is in force, and none of them is a promise.
The last column names a rule of the EU or of the German Federal Office for Information Security (BSI) on the same topic, and the rule can ask for more.

| Topic | Proposal | Related rule |
|---|---|---|
| First answer to a report, written by a person | within 5 working days | BSI TR-03183-3, 4.4.8 |
| Detailed feedback after a first analysis | within 10 working days | BSI TR-03183-3, 4.4.8 |
| Publication of a confirmed vulnerability | within 90 days, extended once by up to 90 days with a reason | BSI TR-03183-3, 4.4.10 |
| Security updates for a release | for 5 years from its release date, delivered through the newest release | Regulation (EU) 2024/2847, Article 13(8) and (10) |
| A security update stays available | for 10 years, or for the rest of the support period if that is longer | Regulation (EU) 2024/2847, Article 13(9) |
| Announcement of a security update | a GitHub security advisory and a `Security` group in the changelog entry, on the day of the release | Regulation (EU) 2024/2847, Annex I Part II (4) and (8) |
| Place of the parts list of an image | next to the image in the registry, under the same version tag | Regulation (EU) 2024/2847, Annex II (9) |

The sources and their dates stand in [cra.md](docs/security/cra.md).

## Repository Security Policies 🔐

The security policies enforced on this repository are documented here:

- [Branch Protection](docs/contributing/tools/github/branch/security.md): Rules enforced on the `main` branch.
- [Repository Settings](docs/contributing/tools/github/repository.md): Repository-wide security configuration.

## Detailed Secure Use Guides 🛡️

Detailed guides for secure use are documented here:

- [User Security Guide](docs/security/user.md)
- [Administrator Security Guide](docs/security/administrator.md)

## Cyber Resilience Act 🇪🇺

- [cra.md](docs/security/cra.md): Duties of the act, what the project does today and what is missing.
- [exploited-vulnerability.md](docs/security/exploited-vulnerability.md): Proposed plan for a vulnerability that attackers already use.
