#!/usr/bin/env bash
# Param:
#   TAG                     core release tag to announce
#   ROLES_APP_CLIENT_ID     client ID of the GitHub App "Infinito.Nexus Roles"
#   ROLES_APP_PRIVATE_KEY   its private key
set -euo pipefail

commit="$(git rev-parse --verify "refs/tags/${TAG}^{commit}")"
python3 -m cli.contributing.role.dispatch --version "${TAG}" --commit "${commit}"
