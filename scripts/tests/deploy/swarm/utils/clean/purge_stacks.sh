#!/usr/bin/env bash
set -euo pipefail

# Per-round swarm purge for the variant matrix: remove each prior-round stack,
# its nginx vhosts on the stack host and its NFS-backed volumes so the next
# round boots from clean state.
# Driven by utils.tests.swarm.matrix between rounds and by the failover
# suite's standalone case for the consumers of a wiped engine; env `apps` is
# the comma/space separated application ids.

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../../../../../.." && pwd)"
# shellcheck source=scripts/tests/deploy/swarm/utils/topology/base.sh
source "${SCRIPT_DIR}/../topology/base.sh"

: "${apps:?apps is not set (e.g. apps=web-app-keycloak,svc-db-postgres)}"
: "${MGR:?MGR is not set; topology/base.sh must define it}"

DIR_VAR_LIB="$(python3 -c "import yaml,sys;print(yaml.safe_load(open(sys.argv[1]))['DIR_VAR_LIB'])" \
	"${REPO_ROOT}/group_vars/all/05_paths.yml")"

read -r -a app_list <<<"${apps//,/ }"

for app_id in "${app_list[@]}"; do
	[ -n "${app_id}" ] || continue

	mapfile -t ctx < <(
		APP_ID="${app_id}" bash -c \
			"source '${SCRIPT_DIR}/../_context.sh' >/dev/null 2>&1; printf '%s\n' \"\${ENTITY}\"; printf '%s' \"\${NFS_VOLUMES}\""
	)
	entity="${ctx[0]:-}"
	[ -n "${entity}" ] || continue

	echo "=== purge_stacks: removing stack '${entity}' (app ${app_id}) ==="
	docker exec "${MGR}" docker stack rm "${entity}" >/dev/null 2>&1 || true # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error

	for _ in $(seq 1 60); do
		remaining="$(docker exec "${MGR}" docker stack ps "${entity}" \
			--format '{{.Name}}' 2>/dev/null | grep -c . || true)"
		[ "${remaining}" -eq 0 ] && break
		sleep 2
	done

	vhosts="$(PYTHONPATH="${REPO_ROOT}" python3 -m utils.cleanup.nginx_vhosts --candidates "${entity}")"
	if [ -n "${vhosts}" ]; then
		echo "=== purge_stacks: removing the nginx vhosts of '${entity}' on ${MGR} ==="
		mapfile -t vhost_paths <<<"${vhosts}"
		docker exec "${MGR}" rm -f -- "${vhost_paths[@]}"
	fi

	for vol in "${ctx[@]:1}"; do
		[ -n "${vol}" ] || continue
		echo "=== purge_stacks: clearing NFS volume '${vol}' (${DIR_VAR_LIB}/${vol}) ==="
		docker exec "${MGR}" sh -c \
			"rm -rf '${DIR_VAR_LIB}/${vol}'/* '${DIR_VAR_LIB}/${vol}'/.[!.]* 2>/dev/null; mkdir -p '${DIR_VAR_LIB}/${vol}'" ||
			echo "warn: clear of NFS volume '${vol}' hit a teardown race, continuing"
	done
done

# shellcheck disable=SC2086  # the lab node lists are space-separated words
for node in ${SWARM_LAB_MANAGERS} ${SWARM_LAB_WORKERS}; do
	docker exec "${node}" docker volume prune -a -f >/dev/null 2>&1 || true # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error
done
