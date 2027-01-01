#!/usr/bin/env bash
set -euo pipefail

# Deploy `apps` on the distro the loop is currently on: the per-app override
# when the app ships one, otherwise the shared dedicated.sh path.
#
# Param:
#   apps                app id under test
#   INFINITO_DISTRO     distro under test (exported by distros.sh)
#   INFINITO_MIGRATION_BASELINE  optional baseline release tag of a migration row

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../../../.." && pwd)"

: "${apps:?apps is required (e.g. apps=web-app-keycloak)}"
: "${INFINITO_DISTRO:?INFINITO_DISTRO is required (exported by scripts/tests/deploy/distros.sh)}"
: "${INFINITO_DEPLOY_MODE:?INFINITO_DEPLOY_MODE is required (declared by the deploy workflow)}"

# shellcheck source=scripts/tests/deploy/utils/filesystem/pick.sh
. "${REPO_ROOT}/scripts/tests/deploy/utils/filesystem/pick.sh"
filesystem_pick "${INFINITO_DEPLOY_MODE}/${apps}/${INFINITO_DISTRO}" runner
if [ -n "${INFINITO_DOCKER_FILESYSTEM:-}" ]; then
	sudo --preserve-env="$(compgen -e | paste -sd, -)" "${REPO_ROOT}/scripts/tests/deploy/utils/filesystem/docker_dataroot.sh" \
		"${INFINITO_DOCKER_FILESYSTEM}" "${INFINITO_DOCKER_FILESYSTEM_REQUIRED}" 60G \
		"${INFINITO_DEPLOY_MODE}-runner" "${REPO_ROOT}/utils/tests/filesystem/set_data_root.py"
fi

INFINITO_IMAGE="$(bash "${REPO_ROOT}/scripts/meta/resolve/image/ci.sh")"
export INFINITO_IMAGE

if [[ -f "${SCRIPT_DIR}/custom/${apps}.sh" ]]; then
	exec bash "${SCRIPT_DIR}/custom/${apps}.sh"
fi

migration_project=infinito-nexus
if [[ -n "${INFINITO_MIGRATION_BASELINE:-}" ]]; then
	# shellcheck source=scripts/tests/deploy/utils/migration.sh
	. "${REPO_ROOT}/scripts/tests/deploy/utils/migration.sh"
	migration_pass1 "${apps}" env COMPOSE_PROJECT_NAME="${migration_project}" INFINITO_PRESERVE_DOCKER_CACHE=true \
		bash scripts/tests/deploy/ci/dedicated.sh --apps "${apps}"
fi
if [[ -n "${INFINITO_MIGRATION_BASELINE:-}" ]]; then
	export COMPOSE_PROJECT_NAME="${migration_project}"
	export INFINITO_PULL_POLICY=missing
	migration_pass2 "${SCRIPT_DIR}/dedicated.sh" --apps "${apps}"
	exit 0
fi

exec "${SCRIPT_DIR}/dedicated.sh" --apps "${apps}"
