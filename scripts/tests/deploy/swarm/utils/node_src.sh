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

unpack() {
	local node="${1:?usage: unpack <node> [tar option]...}"
	shift
	echo "==> ${node}: ${dest} <- ${tree}"
	docker exec -i "${node}" sh -c 'dest="$1" && shift && mkdir -p "${dest}" && find "${dest}" -mindepth 1 -delete && tar -C "${dest}" "$@" -xpf -' sh "${dest}" "$@" <"${archive}"
}

for node in "${MGR:?}" "${WRK1:?}" "${WRK2:?}"; do
	unpack "${node}"
done
for node in "${NFS_SERVER:?}" "${BACKUP_NODE:?}"; do
	unpack "${node}" --exclude=./locale
done
