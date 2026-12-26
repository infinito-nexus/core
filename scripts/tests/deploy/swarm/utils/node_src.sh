#!/usr/bin/env bash
# Param:
#   $1                     root of the checkout whose tree replaces the node source of every lab node
#   INFINITO_NODE_SRC_DIR  in-node source dir the routines read
#   MGR WRK1 WRK2 NFS_SERVER BACKUP_NODE  lab node containers (topology SPOT)
set -euo pipefail

tree="${1:?usage: node_src.sh <checkout root>}"
dest="${INFINITO_NODE_SRC_DIR:?INFINITO_NODE_SRC_DIR is not set - source scripts/meta/env/load.sh first}"
archive="$(mktemp)"
trap 'rm -f "${archive}"' EXIT

tar -C "${tree}" --exclude=./build/vulnerability-db -cf "${archive}" .
for node in "${MGR:?}" "${WRK1:?}" "${WRK2:?}" "${NFS_SERVER:?}" "${BACKUP_NODE:?}"; do
	echo "==> ${node}: ${dest} <- ${tree}"
	docker exec -i "${node}" sh -c 'mkdir -p "$1" && find "$1" -mindepth 1 -delete && tar -C "$1" -xpf -' sh "${dest}" <"${archive}"
done
