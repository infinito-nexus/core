#!/usr/bin/env bash
# Provision the per-round test inventory. The nfs-server group is wired by
# utils/tests/swarm/extend_inventory.py, not via --include; the variant
# overlay and credential-generation variant map arrive per round from the
# matrix orchestrator and are empty in the standalone single-round path.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# shellcheck disable=SC1091
source "${SCRIPT_DIR}/../utils/_context.sh"

mapfile -t includes < <(python3 -m utils.tests.swarm.derive_includes)

INV_DIR="${INFINITO_INVENTORY_DIR:-/tmp/inv}" # nocheck: swarm-test base (matrix sets it per round; /tmp/inv standalone)
mkdir -p "${INV_DIR}"

: "${INFINITO_INVENTORY_VARS_FILE:?INFINITO_INVENTORY_VARS_FILE is not set — source scripts/meta/env/load.sh first}"

provision_args=(
	--host "${MGR}"
	--include "${includes[@]}"
	--workers 2
	--vars-file "${INFINITO_INVENTORY_VARS_FILE}"
)
if [[ -n "${INFINITO_VARS_PAYLOAD:-}" ]]; then
	provision_args+=(--vars "${INFINITO_VARS_PAYLOAD}")
fi
if [[ -n "${INFINITO_APP_VARIANTS:-}" ]]; then
	provision_args+=(--app-variants "${INFINITO_APP_VARIANTS}")
fi
if [[ "${INFINITO_GHCR_MIRROR:?INFINITO_GHCR_MIRROR must be set}" == "true" ]]; then
	: "${INFINITO_GHCR_MIRROR_PREFIX:?required when INFINITO_GHCR_MIRROR=true}"
	coordinates="$(python3 -c 'from utils.docker.mirror import ghcr_coordinates; print(*(ghcr_coordinates() or ()))')" || exit 1
	read -r ghcr_namespace ghcr_repository <<<"${coordinates}"
	: "${ghcr_repository:?no GHCR mirror repository: set INFINITO_GHCR_MIRROR_REPOSITORY or GITHUB_REPOSITORY}"
	mirrors_file="${INV_DIR}/mirrors.yml"
	python3 -m cli.contributing.mirror.resolver \
		--repo-root . \
		--ghcr-namespace "${ghcr_namespace}" \
		--ghcr-repository "${ghcr_repository}" \
		--ghcr-prefix "${INFINITO_GHCR_MIRROR_PREFIX}" \
		>"${mirrors_file}"
	provision_args+=(--mirror "${mirrors_file}")
	echo "[swarm-test] mirrors.yml generated: ${mirrors_file}"
fi

python3 -m cli.administration.inventory.provision "${INV_DIR}" "${provision_args[@]}"

cp "${INV_DIR}/host_vars/${MGR}.yml" "${INV_DIR}/host_vars/${WRK1}.yml"
cp "${INV_DIR}/host_vars/${MGR}.yml" "${INV_DIR}/host_vars/${WRK2}.yml"
cp "${INV_DIR}/host_vars/${MGR}.yml" "${INV_DIR}/host_vars/${NFS_SERVER:?}.yml"
cp "${INV_DIR}/host_vars/${MGR}.yml" "${INV_DIR}/host_vars/${BACKUP_NODE:?}.yml"
cp "${INV_DIR}/host_vars/${MGR}.yml" "${INV_DIR}/host_vars/${PROXMOX_NODE:?}.yml"
