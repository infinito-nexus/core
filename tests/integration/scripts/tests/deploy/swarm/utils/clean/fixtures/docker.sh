#!/usr/bin/env bash
set -euo pipefail

printf 'docker %s\n' "$*" >>"${STUB_LOG}"
case "$*" in
"network ls"*) echo "other-swarm-lab" ;;
"network inspect"*Subnet*) echo "${INFINITO_SWARM_LAB_SUBNET}" ;;
"network inspect"*Containers*) echo "${STUB_CONTAINERS}" ;;
"network inspect"*) exit 1 ;;
"ps -a"*) echo "lab-node" ;;
esac
