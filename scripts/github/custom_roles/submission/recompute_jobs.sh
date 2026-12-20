#!/usr/bin/env bash
# Param:
#   ROLE               the submitted role
#   DIRECTORY          checkout of the role repository under GITHUB_WORKSPACE
#   GITHUB_WORKSPACE   runner workspace holding verify-run/job-list.json
# Run from the core checkout at the role's pinned release.
set -euo pipefail

repository="${GITHUB_WORKSPACE}/${DIRECTORY}"
cp -a "${repository}/roles/${ROLE}" "roles/${ROLE}"
python3 -m cli.contributing.role.verify check --repository "${repository}" --role "${ROLE}" --job-list "${GITHUB_WORKSPACE}/verify-run/job-list.json"
