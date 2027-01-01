#!/usr/bin/env bash
# Renders the swarm lab structure into GITHUB_STEP_SUMMARY: the topology
# SPOT roles (manager, workers, NFS, backup) plus the live node list and
# service placement read from the manager. Inputs via env (topology
# export.sh): SWARM_NAME MGR SWARM_LAB_MANAGERS SWARM_LAB_WORKERS
# NFS_SERVER BACKUP_NODE SWARM_LAB_NETWORK GITHUB_STEP_SUMMARY.
set -euo pipefail

: "${GITHUB_STEP_SUMMARY:?GITHUB_STEP_SUMMARY must be set}"
: "${MGR:?topology export.sh must run first}"
: "${INFINITO_DISTRO:?INFINITO_DISTRO must be set}"

dexec() {
	timeout 30 docker exec "$@" 2>&1 || echo "(unreachable)"
}

{
	echo "## 🕸️ Swarm structure — ${SWARM_NAME:-unknown} (${INFINITO_DISTRO})"
	echo
	echo "| Role | Host |"
	echo "|---|---|"
	echo "| managers | \`${SWARM_LAB_MANAGERS}\` |"
	echo "| workers | \`${SWARM_LAB_WORKERS}\` |"
	echo "| NFS server | \`${NFS_SERVER}\` |"
	echo "| backup node | \`${BACKUP_NODE}\` |"
	echo "| lab network | \`${SWARM_LAB_NETWORK}\` |"
	echo
	echo "### Nodes"
	echo
	echo '```'
	dexec "${MGR}" docker node ls
	echo '```'
	echo
	echo "### Service placement"
	echo
	echo '```'
	# shellcheck disable=SC2016  # $(...) must expand inside the manager, not here
	dexec "${MGR}" sh -c \
		'docker service ps $(docker service ls -q) --format "table {{.Name}}\t{{.Node}}\t{{.CurrentState}}" 2>/dev/null | sort -u'
	echo '```'
} >>"${GITHUB_STEP_SUMMARY}"
