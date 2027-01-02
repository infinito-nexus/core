#!/usr/bin/env bash
# Upgrade leg of a deploy: the release deploys first, the commit migrates over it.
#
# Reads:
#   INFINITO_UPGRADE_FROM  commit or branch of origin that holds the release
#   INFINITO_CONTAINER     container whose inner docker holds the stacks: the infinito
#                          container, or a swarm node in the swarm printers
#   MGR, WRK1, WRK2        swarm nodes, read by the swarm printers only

# Param: $@ command run with the release checked out; the commit returns afterwards, also when it fails
upgrade_run() {
	local commit rc=0
	if ! git diff --quiet HEAD; then
		echo "[ERROR] The upgrade checks out ${INFINITO_UPGRADE_FROM} and refuses a tree with changed tracked files" >&2
		return 1
	fi
	commit="$(git rev-parse HEAD)"
	if [[ "$(git rev-parse --is-shallow-repository)" == "true" ]]; then
		git fetch --quiet --depth=1 --no-tags origin "${INFINITO_UPGRADE_FROM}"
	else
		git fetch --quiet --no-tags origin "${INFINITO_UPGRADE_FROM}"
	fi
	git checkout --quiet --detach FETCH_HEAD
	echo ">>> ${INFINITO_UPGRADE_FROM} is $(git rev-parse HEAD): $*"
	"$@" || rc=$?
	git checkout --quiet --detach "${commit}"
	return "${rc}"
}

# Prints: one sorted "<name> <created>" line per named volume of the inner docker
upgrade_volumes() {
	docker exec "${INFINITO_CONTAINER}" sh -c \
		'docker volume ls --quiet | grep -vxE "[0-9a-f]{64}" | xargs -r docker volume inspect --format "{{.Name}} {{.CreatedAt}}"' |
		sort
}

# Prints: one "<name> <subnet>..." line per network of the inner docker
upgrade_networks() {
	docker exec "${INFINITO_CONTAINER}" sh -c \
		'docker network ls --quiet | xargs -r docker network inspect --format "{{.Name}} {{range .IPAM.Config}}{{.Subnet}} {{end}}"'
}

# Prints: one sorted "<node> <name> <created>" line per named volume of every swarm node
upgrade_swarm_volumes() {
	local node
	for node in "${MGR}" "${WRK1}" "${WRK2}"; do
		INFINITO_CONTAINER="${node}" upgrade_volumes | sed "s|^|${node} |"
	done | sort
}

# Prints: one "<name> <subnet>..." line per network of every swarm node
upgrade_swarm_networks() {
	local node
	for node in "${MGR}" "${WRK1}" "${WRK2}"; do
		INFINITO_CONTAINER="${node}" upgrade_networks
	done
}

# Param: $1 directory that receives <node>/opt/compose/<stack>/compose.yml of every swarm node
upgrade_swarm_stack_files() {
	local node
	for node in "${MGR}" "${WRK1}" "${WRK2}"; do
		mkdir -p "${1}/${node}"
		docker exec "${node}" sh -c \
			'cd / && find opt/compose -mindepth 2 -maxdepth 2 -name compose.yml | tar -cf - -T -' |
			tar -C "${1}/${node}" -xf -
	done
}
