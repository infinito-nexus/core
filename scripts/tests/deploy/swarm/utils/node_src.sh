#!/usr/bin/env bash
# Param:
#   $1                     root of the checkout whose tree replaces the node source of every lab node
#   INFINITO_NODE_SRC_DIR  in-node source dir the routines read
#   SWARM_LAB_NODES        lab node containers, space-separated (topology SPOT)
set -euo pipefail

tree="${1:?usage: node_src.sh <checkout root>}"
dest="${INFINITO_NODE_SRC_DIR:?INFINITO_NODE_SRC_DIR is not set - source scripts/meta/env/load.sh first}"
archive="$(mktemp)"
trap 'rm -f "${archive}"' EXIT

tar -C "${tree}" --exclude=./build/vulnerability-db -cf "${archive}" .
# shellcheck disable=SC2086  # the lab node lists are space-separated words
for node in ${SWARM_LAB_NODES:?run utils/topology/export.sh first}; do
	echo "==> ${node}: ${dest} <- ${tree}"
	docker exec -i "${node}" sh -c 'mkdir -p "$1" && find "$1" -mindepth 1 -delete && tar -C "$1" -xpf -' sh "${dest}" <"${archive}"
done
