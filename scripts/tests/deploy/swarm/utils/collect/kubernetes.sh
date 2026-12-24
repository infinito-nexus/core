#!/usr/bin/env bash
# Param:
#   INFINITO_RESCUE_DIAGNOSTICS_DIR  host dir the snapshot lands under
#   SWARM_LAB_MANAGERS               control servers of the lab, the first one answers kubectl
#   SWARM_LAB_WORKERS                the other nodes of the cluster
set -uo pipefail

: "${INFINITO_RESCUE_DIAGNOSTICS_DIR:?}" "${SWARM_LAB_MANAGERS:?}" "${SWARM_LAB_WORKERS:?}"

OUT="${INFINITO_RESCUE_DIAGNOSTICS_DIR}/kubernetes"
mkdir -p "${OUT}"

read -ra nodes <<<"${SWARM_LAB_MANAGERS} ${SWARM_LAB_WORKERS}"

for node in "${nodes[@]}"; do
	timeout 60 docker exec "${node}" journalctl -u k3s --no-pager -n 5000 >"${OUT}/${node}-k3s.log" 2>&1
	timeout 30 docker exec "${node}" systemctl status --no-pager --full --lines 0 k3s >"${OUT}/${node}-unit.log" 2>&1
	timeout 30 docker exec "${node}" df -h >"${OUT}/${node}-disk.log" 2>&1
	echo "=== ${node}: last warnings of k3s ==="
	grep -E 'level=(warning|error|fatal)|^[A-Z][a-z]{2} .* [EF][0-9]{4} ' "${OUT}/${node}-k3s.log" | tail -n 15
done

# Exception: `kubectl describe` and `get -o yaml` print the passwords an app
# takes as plain environment variables; only the wide tables are safe to keep.
for what in nodes pods services persistentvolumeclaims events; do
	timeout 30 docker exec "${nodes[0]}" k3s kubectl get "${what}" --all-namespaces -o wide >"${OUT}/${what}.log" 2>&1
done
echo "=== nodes ==="
cat "${OUT}/nodes.log"
echo "=== pods ==="
cat "${OUT}/pods.log"
echo "Kubernetes diagnostics -> ${OUT}"
