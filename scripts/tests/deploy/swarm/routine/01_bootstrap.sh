#!/usr/bin/env bash
# SPOT for the cluster bring-up, one CI step: host-side compose build + up (node
# image layered on the distro's infinito image, so python + ansible + the CLI are
# baked -- no per-node .deb bootstrap), then every node concern (systemd wait,
# IPs, lab DNS, repo unpack) via compose/swarm/playbook.yml over the docker
# connection. Host-side pre-clean here is only the bind-mount dir + leftover
# containers; stale root-owned NFS writes are wiped in-node by the play (this
# often non-root act runner cannot delete them).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

set -a
# shellcheck source=scripts/tests/deploy/swarm/utils/topology/base.sh
. "${SCRIPT_DIR}/../utils/topology/base.sh"
set +a

# shellcheck source=scripts/meta/env/load.sh
source "${SCRIPT_DIR}/../../../../../scripts/meta/env/load.sh"

: "${RUNNER_TEMP:?}" "${APP_ID:?}" "${INFINITO_DOMAIN:?}" "${INFINITO_CONTAINER:?}"

if command -v apt-get >/dev/null 2>&1; then
	APT_TIMEOUT=10m
	APT_OPTS=(-o Acquire::Retries=5 -o Acquire::http::Timeout=30 -o Acquire::https::Timeout=30)
	if [ "$(id -u)" -eq 0 ]; then
		timeout -k 30 "${APT_TIMEOUT}" apt-get "${APT_OPTS[@]}" update -qq || true # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error
	else
		sudo --preserve-env="$(compgen -e | paste -sd, -)" timeout -k 30 "${APT_TIMEOUT}" apt-get "${APT_OPTS[@]}" update -qq || true # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error
	fi
fi

# Param: $1 sysctl key, $2 lowest value the lab needs
raise_sysctl() {
	local have
	have="$(sysctl -n "$1" 2>/dev/null || echo 0)"
	[ "${have}" -lt "$2" ] || return 0
	if [ "$(id -u)" -eq 0 ]; then
		sysctl -qw "$1=$2"
	else
		sudo sysctl -qw "$1=$2"
	fi
	echo "==> raised $1 from ${have} to $2"
}
raise_sysctl fs.inotify.max_user_instances 8192
raise_sysctl fs.inotify.max_user_watches 524288
raise_sysctl fs.inotify.max_queued_events 65536

if docker exec "${INFINITO_CONTAINER}" docker ps --format '{{.Names}}' 2>/dev/null | grep -qx 'tor'; then
	echo "==> quiescing CI compose tor (competing onion publisher)"
	docker exec "${INFINITO_CONTAINER}" docker stop tor
fi

bash "${SCRIPT_DIR}/../utils/unmount/nfs_mounts.sh" "${NFS_SERVER}" >/dev/null 2>&1 || true # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error
bash "${SCRIPT_DIR}/../utils/unmount/host_state.sh" "${INFINITO_DIR_VAR_LIB:?}"
read -ra all_nodes <<<"${SWARM_LAB_ALL_NODES:?run utils/topology/export.sh first}"
for node in "${all_nodes[@]}"; do
	docker rm -f -v "${node}" >/dev/null 2>&1 || true # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error
done
docker volume rm "${SWARM_NAME}_nfs-export" >/dev/null 2>&1 || true # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error

REPO_ROOT="$(cd "${SCRIPT_DIR}/../../../../.." && pwd)"
read -ra LAB_NODES <<<"${SWARM_LAB_NODES:?run utils/topology/export.sh first}"
LAB_PROFILES=(--profile drill)
proxmox_profile="$(PYTHONPATH="${REPO_ROOT}" python3 -m utils.tests.swarm.proxmox_host "${APP_ID}")"
if [ -n "${proxmox_profile}" ]; then
	echo "==> ${APP_ID} deploys a flavor that runs alone on ${PROXMOX_NODE}; bringing it up"
	LAB_NODES+=("${PROXMOX_NODE}")
	LAB_PROFILES+=(--profile "${proxmox_profile}")
fi
LAB_BAND="${#all_nodes[@]}"
if [ -z "${INFINITO_IMAGE:-}" ]; then
	INFINITO_IMAGE="$(bash "${REPO_ROOT}/scripts/meta/resolve/image/local.sh")"
	export INFINITO_IMAGE
	if ! docker image inspect "${INFINITO_IMAGE}" >/dev/null 2>&1; then
		echo "==> building local infinito image ${INFINITO_IMAGE} for distro ${INFINITO_DISTRO}"
		make -C "${REPO_ROOT}" build
	fi
fi

COMPOSE_FILE="${SCRIPT_DIR}/../../../../../compose/swarm/compose.yml"
COMPOSE_ARGS=(-f "${COMPOSE_FILE}")
if [ "${INFINITO_SWARM_DB_TOPOLOGY:?run utils/topology/export.sh first}" = "ha" ]; then
	COMPOSE_ARGS+=(-f "${SCRIPT_DIR}/../../../../../compose/swarm/ha.override.yml")
fi
if [ "${INFINITO_DEPLOY_MODE}" = "kubernetes" ]; then
	COMPOSE_ARGS+=(-f "${SCRIPT_DIR}/../../../../../compose/swarm/kubernetes.override.yml")
fi
CACHE_NET="$(cd "${REPO_ROOT}" && python3 -m cli.administration.infra attach)"
if [ -n "${CACHE_NET}" ]; then
	echo "==> infra runner attached on ${CACHE_NET}; wiring swarm nodes to it"
	echo "==> registry-cache CA source: ${INFINITO_CACHE_REGISTRY_CA_HOST_PATH:?Run 'make dotenv' to generate the .env single source of truth}"
	python3 -m cli.meta.cache
	COMPOSE_ARGS+=(-f "${SCRIPT_DIR}/../../../../../compose/swarm/cache.override.yml")
	if [ "${INFINITO_SWARM_DB_TOPOLOGY}" = "ha" ]; then
		COMPOSE_ARGS+=(-f "${SCRIPT_DIR}/../../../../../compose/swarm/ha/cache.override.yml")
	fi
	if [ -n "${INFINITO_CACHE_SHARED_HOST_PATH:-}" ]; then
		echo "==> shared package cache ${INFINITO_CACHE_SHARED_HOST_PATH} mounted into every node"
		COMPOSE_ARGS+=(-f "${SCRIPT_DIR}/../../../../../compose/swarm/shared-cache.override.yml")
		if [ "${INFINITO_SWARM_DB_TOPOLOGY}" = "ha" ]; then
			COMPOSE_ARGS+=(-f "${SCRIPT_DIR}/../../../../../compose/swarm/ha/shared-cache.override.yml")
		fi
		if [ -n "${INFINITO_CACHE_HOST_PACMAN_PATH:-}" ]; then
			echo "==> host pacman cache ${INFINITO_CACHE_HOST_PACMAN_PATH} mounted read-only into every node"
			COMPOSE_ARGS+=(-f "${SCRIPT_DIR}/../../../../../compose/swarm/pacman.override.yml")
			if [ "${INFINITO_SWARM_DB_TOPOLOGY}" = "ha" ]; then
				COMPOSE_ARGS+=(-f "${SCRIPT_DIR}/../../../../../compose/swarm/ha/pacman.override.yml")
			fi
		fi
	fi
fi

build_attempts=3
for attempt in $(seq 1 "${build_attempts}"); do
	docker compose "${COMPOSE_ARGS[@]}" -p "${SWARM_NAME}" "${LAB_PROFILES[@]}" build && break
	if [ "${attempt}" -eq "${build_attempts}" ]; then
		echo "FAILURE: node image build failed after ${build_attempts} attempts" >&2
		exit 1
	fi
	sleep $((attempt * 5))
done

docker compose "${COMPOSE_ARGS[@]}" -p "${SWARM_NAME}" "${LAB_PROFILES[@]}" up -d

if [ -n "${CACHE_NET}" ]; then
	cache_subnet="$(docker network inspect "${CACHE_NET}" \
		--format '{{range .IPAM.Config}}{{println .Subnet}}{{end}}' 2>/dev/null |
		grep -F . | head -n1 || true)"
	case "${cache_subnet}" in
	*.0/24) ;;
	*)
		echo "FAILURE: ${CACHE_NET} reports IPv4 subnet '${cache_subnet:-<none>}'; the node pinning below only holds for a x.y.z.0/24" >&2
		exit 1
		;;
	esac
	cache_prefix="${cache_subnet%.0/24}"

	node_octet=$((200 + INFINITO_INSTANCE * LAB_BAND))
	pin_nodes=true
	if [ "$((node_octet + LAB_BAND - 1))" -gt 254 ]; then
		echo "==> INFINITO_INSTANCE=${INFINITO_INSTANCE} leaves no pinned node band in ${cache_prefix}.0/24; Docker assigns the node addresses from ${CACHE_NET}'s pool" >&2
		pin_nodes=false
	fi

	for node in "${LAB_NODES[@]}"; do
		connect_args=()
		if [ "${pin_nodes}" = true ]; then
			connect_args=(--ip "${cache_prefix}.${node_octet}")
		fi
		if ! connect_err="$(docker network connect "${connect_args[@]}" "${CACHE_NET}" "${node}" 2>&1)"; then
			case "${connect_err}" in
			*"already exists in network"* | *"already attached to network"*)
				echo "==> ${node} already on ${CACHE_NET}; keeping its current address" >&2
				;;
			*)
				echo "FAILURE: cannot attach ${node} to ${CACHE_NET} (${connect_args[*]:-pool address}): ${connect_err}" >&2
				exit 1
				;;
			esac
		fi
		node_octet=$((node_octet + 1))
	done
fi

ansible-playbook \
	-i "$(
		IFS=,
		echo "${LAB_NODES[*]}"
	)," \
	-c docker \
	"${SCRIPT_DIR}/../../../../../compose/swarm/playbook.yml"
