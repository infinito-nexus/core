#!/usr/bin/env bash
# shellcheck disable=SC2034  # variables are consumed by callers that source this file

# Naming constants are the SPOT in default.env, shared with the Python harness
# (utils/tests/swarm/*).
_repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../../../.." && pwd)"
_default_env="${_repo_root}/default.env"

_swarm_topology_sources() {
	if [ -f "${_repo_root}/.env" ]; then
		grep -hE '^INFINITO_SWARM_[A-Z0-9_]+=' "${_repo_root}/.env" || [ "$?" -eq 1 ]
	fi
	grep -hE '^INFINITO_SWARM_[A-Z0-9_]+=' "$_default_env"
}

_swarm_topology_unparsable="$(_swarm_topology_sources | grep -vE '^[A-Z0-9_]+=([^"]*|"[^"]*")$' || [ "$?" -eq 1 ])"
if [ -n "${_swarm_topology_unparsable}" ]; then
	echo "[ERROR] unparsable swarm topology assignment(s): ${_swarm_topology_unparsable}" >&2
	exit 1
fi

# shellcheck source=/dev/null
source <(_swarm_topology_sources | sed -E 's/^([A-Z0-9_]+)="?([^"]*)"?$/: "${\1:=\2}"/')

if [ "${INFINITO_DEPLOY_MODE:-}" = "kubernetes" ]; then
	INFINITO_SWARM_DB_TOPOLOGY=ha
fi

: "${SWARM_NAME:?SWARM_NAME is required (cluster id) - pass name= to the make target}"
SWARM_PREFIX="${SWARM_NAME}-"

MGR="${SWARM_PREFIX}${INFINITO_SWARM_MGR_NAME}"

NFS_EXPORT_BASE="$(grep -E '^  export_base:' "${_repo_root}/roles/svc-storage-nfs-server/meta/services.yml" | awk '{print $2}')"
: "${NFS_EXPORT_BASE:?export_base missing in svc-storage-nfs-server meta/services.yml}"

NFS_STATE_SUBDIR="$(grep '^STATE_SUBDIR = ' "${_repo_root}/utils/storage/nfs.py" | cut -d'"' -f2)"
: "${NFS_STATE_SUBDIR:?STATE_SUBDIR missing in utils/storage/nfs.py}"

NFS_STATE_PATH="${NFS_EXPORT_BASE}/${NFS_STATE_SUBDIR}"

NFS_SERVER="${SWARM_PREFIX}${INFINITO_SWARM_NFS_NAME}"

BACKUP_NODE="${SWARM_PREFIX}${INFINITO_SWARM_BACKUP_NAME}"

PROXMOX_NODE="${SWARM_PREFIX}${INFINITO_SWARM_PROXMOX_NAME}"

SWARM_LAB_NETWORK="${SWARM_PREFIX}${INFINITO_SWARM_LAB_NET_NAME}"

NFS_EXPORT_VOLUME="${SWARM_NAME}_nfs-export"

WRK1="${SWARM_PREFIX}${INFINITO_SWARM_WRK1_NAME}"

WRK2="${SWARM_PREFIX}${INFINITO_SWARM_WRK2_NAME}"

MGR2="${SWARM_PREFIX}${INFINITO_SWARM_MGR2_NAME}"

MGR3="${SWARM_PREFIX}${INFINITO_SWARM_MGR3_NAME}"

case "${INFINITO_SWARM_DB_TOPOLOGY}" in
standalone)
	SWARM_LAB_MANAGERS="${MGR}"
	SWARM_LAB_WORKERS="${WRK1} ${WRK2}"
	SWARM_LAB_NODES="${MGR} ${WRK1} ${WRK2} ${NFS_SERVER} ${BACKUP_NODE}"
	;;
ha)
	SWARM_LAB_MANAGERS="${MGR} ${MGR2} ${MGR3}"
	SWARM_LAB_WORKERS="${WRK1}"
	SWARM_LAB_NODES="${MGR} ${MGR2} ${MGR3} ${WRK1} ${NFS_SERVER} ${BACKUP_NODE}"
	;;
*)
	echo "[ERROR] INFINITO_SWARM_DB_TOPOLOGY must be standalone or ha, got '${INFINITO_SWARM_DB_TOPOLOGY}'" >&2
	exit 1
	;;
esac

SWARM_LAB_ALL_NODES="${MGR} ${MGR2} ${MGR3} ${WRK1} ${WRK2} ${NFS_SERVER} ${BACKUP_NODE} ${PROXMOX_NODE}"

MGR_IP="${INFINITO_SWARM_MGR_IP}"

NFS_IP="${INFINITO_SWARM_NFS_IP}"

BACKUP_IP="${INFINITO_SWARM_BACKUP_IP}"

PROXMOX_IP="${INFINITO_SWARM_PROXMOX_IP}"
