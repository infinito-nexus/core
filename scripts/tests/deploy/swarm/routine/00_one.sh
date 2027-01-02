#!/usr/bin/env bash
set -euo pipefail

# Full swarm drill for ONE distro: bring the lab cluster up, matrix-deploy the
# app, seed/drain/assert, then always collect artefacts and tear the cluster
# down.
#
# The whole drill is one CI step, so $GITHUB_ENV writes never come back into the
# environment: the topology is sourced here, and the 05 -> 06 -> 07 -> 08 handover goes
# through SWARM_DRILL_ENV, freshly created per distro so the previous distro's
# node names cannot leak into this one.
#
# Param:
#   APP_ID                              app id under test
#   SWARM_NAME                          cluster id
#   INFINITO_DISTRO                     distro under test (exported by distros.sh)
#   INFINITO_IMAGE_TAG                  tag the published node image is looked up under
#   INFINITO_RESCUE_DIAGNOSTICS_BASE    host dir the rescue snapshots land under
#   INFINITO_SWARM_STEP_TIMEOUT_MINUTES deploy-step ceiling
#   variant                             optional matrix variant pin
#   disable                             optional provider keys to render disabled,
#                                       minus SWARM_REQUIRED_SERVICES
#   network                             optional node NETWORK_MODE of the row
#   INFINITO_SWARM_VPN                  'true' deploys the WireGuard mesh with the
#                                       cluster; anything else leaves it out entirely
#   INFINITO_IP_FLAVOR                  legacy or standard; standard gives the lab
#                                       network and every node an IPv6 address, bakes
#                                       [ipv6, ipv4] into the swarm hosts and probes
#                                       the IPv6 edge after the matrix deploy
#   INFINITO_IP_FLAVOR_FROM             empty, or the flavor the first deploy bakes in
#                                       before the update pass switches to
#                                       INFINITO_IP_FLAVOR_TO with --migrate; needs
#                                       INFINITO_IP_FLAVOR=standard and one pinned variant
#   INFINITO_IP_FLAVOR_TO               empty, or the flavor of the update pass, which the
#                                       probes after the matrix deploy check: the IPv6
#                                       edge for standard, no IPv6 left for legacy
#   INFINITO_UPGRADE_FROM               empty, or a commit or branch of origin whose
#                                       matrix deploys first; this commit then deploys
#                                       over its inventory with --migrate and fails when
#                                       a named volume of a node does not survive or a
#                                       rendered file changes beyond the subnet moves and
#                                       cli/meta/ci/upgrade/parity/allow.yml; needs
#                                       legacy, the direct transport and one pinned
#                                       variant, and skips the backup drill of this commit
#   INFINITO_MIGRATION_BASELINE         optional baseline release tag of a migration row
#   INFINITO_SWARM_PART                 'first' to 'sixth' job of a split row,
#                                       empty for a whole row
#
# Exports:
#   MGR/WRK1/WRK2/NFS_SERVER/BACKUP_NODE and their *_IP peers, from the topology SPOT
#   SWARM_DRILL_ENV                     handover file for the routine steps
#   INFINITO_IP6                        standard only: the manager's lab IPv6 address,
#                                       the swarm inventory's networks.internet.ip6

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../../../../.." && pwd)"
cd "${REPO_ROOT}"

set -a
# shellcheck source=scripts/tests/deploy/swarm/utils/topology/base.sh
. "${SCRIPT_DIR}/../utils/topology/base.sh"
set +a

SWARM_DRILL_ENV="$(mktemp)"
export SWARM_DRILL_ENV

: "${APP_ID:?APP_ID is required (matrix.apps)}"
: "${INFINITO_DISTRO:?INFINITO_DISTRO is required (exported by scripts/tests/deploy/distros.sh)}"
: "${INFINITO_IMAGE_TAG:?INFINITO_IMAGE_TAG is required (source scripts/meta/env/load.sh before invoking this script)}"
: "${INFINITO_RESCUE_DIAGNOSTICS_BASE:?INFINITO_RESCUE_DIAGNOSTICS_BASE is required}"
: "${INFINITO_SWARM_STEP_TIMEOUT_MINUTES:?INFINITO_SWARM_STEP_TIMEOUT_MINUTES is required}"
: "${INFINITO_SWARM_TEARDOWN_RESERVE_SECONDS:?INFINITO_SWARM_TEARDOWN_RESERVE_SECONDS is required}"

SWARM_REQUIRED_SERVICES="node nfs-server container_backup nfs_backup"
if [ -n "${disable:-}" ]; then
	_keep="" _drop=""
	IFS=', ' read -r -a _keys <<<"${disable}"
	for _key in "${_keys[@]}"; do
		[ -n "${_key}" ] || continue
		case " ${SWARM_REQUIRED_SERVICES} " in
		*" ${_key} "*) _drop="${_drop}${_drop:+,}${_key}" ;;
		*) _keep="${_keep}${_keep:+,}${_key}" ;;
		esac
	done
	if [ -n "${_drop}" ]; then
		echo "==> disable: keeping '${_drop}' enabled -- the swarm drill needs them"
	fi
	disable="${_keep}"
	export disable
	unset _keep _drop _key _keys
fi

teardown_floor_seconds=120
collect_floor_seconds=120
index_floor_seconds=30
rescue_margin_seconds=10

# Param: $1 nominal seconds for this step
# Param: $2 seconds to leave behind for the steps that follow it
# Param: $3.. the command to run
run_within_deadline() {
	_nominal=${1}
	_leave=${2}
	shift 2
	if [ -n "${INFINITO_CI_DISTRO_DEADLINE_EPOCH:-}" ]; then # nocheck: distros.sh computes this epoch from the sweep budget at run time; a static default would be a stale timestamp
		_usable=$((INFINITO_CI_DISTRO_DEADLINE_EPOCH - $(date +%s) - _leave)) # nocheck: run-time state, not a configurable default
		if [ "${_usable}" -lt 5 ]; then
			echo "==> teardown: no budget left before the sweep deadline, skipping ${1}"
			return 0
		fi
		if [ "${_usable}" -lt "${_nominal}" ]; then
			echo "==> teardown: capping ${1} at ${_usable}s of ${_nominal}s to hold the sweep deadline"
			_nominal=${_usable}
		fi
	fi
	_rc=0
	RESCUE_DEADLINE="$(($(date +%s) + _nominal - rescue_margin_seconds))" timeout "${_nominal}" "$@" || _rc=$?
	if [ "${_rc}" -eq 124 ]; then
		echo "==> teardown: ${1} was cut off at ${_nominal}s, so whatever it collects is incomplete"
	fi
	return "${_rc}"
}

collect_and_teardown() {
	rc=${1:-$?}
	[ -n "${_teardown_done:-}" ] && return 0
	_teardown_done=1

	if [ "${rc}" -ne 0 ]; then
		rescue_dir="${INFINITO_RESCUE_DIAGNOSTICS_BASE}/${INFINITO_DISTRO}/${APP_ID}"
		INFINITO_RESCUE_DIAGNOSTICS_DIR="${rescue_dir}" \
			run_within_deadline 1500 "$((collect_floor_seconds * 2 + index_floor_seconds * 2 + teardown_floor_seconds))" \
			python3 utils/diagnostics/container.py \
			"${APP_ID}" "post-deploy failure" || true # nocheck: shell-or-true -- best-effort diagnostics + teardown in the EXIT trap
		INFINITO_RESCUE_DIAGNOSTICS_DIR="${rescue_dir}" \
			run_within_deadline 900 "$((collect_floor_seconds + index_floor_seconds * 2 + teardown_floor_seconds))" \
			bash "${SCRIPT_DIR}/../utils/collect/diagnostics.sh" || true # nocheck: shell-or-true -- best-effort diagnostics + teardown in the EXIT trap
		run_within_deadline 300 "$((collect_floor_seconds + index_floor_seconds + teardown_floor_seconds))" \
			bash "${REPO_ROOT}/scripts/tests/deploy/utils/rescue/index.sh" "${rescue_dir}" || true # nocheck: shell-or-true -- best-effort diagnostics + teardown in the EXIT trap
	fi

	run_within_deadline 900 "$((index_floor_seconds + teardown_floor_seconds))" \
		bash "${SCRIPT_DIR}/../utils/collect/playwright_reports.sh" || true # nocheck: shell-or-true -- best-effort diagnostics + teardown in the EXIT trap
	run_within_deadline 300 "${teardown_floor_seconds}" \
		bash "${SCRIPT_DIR}/../utils/collect/topology_summary.sh" || true # nocheck: shell-or-true -- best-effort diagnostics + teardown in the EXIT trap
	run_within_deadline 900 0 \
		bash "${SCRIPT_DIR}/../utils/clean/teardown.sh" || true # nocheck: shell-or-true -- best-effort diagnostics + teardown in the EXIT trap

	return "${rc}"
}
trap collect_and_teardown EXIT
trap 'collect_and_teardown 143' TERM

# shellcheck source=scripts/tests/deploy/utils/filesystem/pick.sh
. "${REPO_ROOT}/scripts/tests/deploy/utils/filesystem/pick.sh"
filesystem_pick "swarm/${APP_ID}/${INFINITO_DISTRO}" node

INFINITO_IMAGE="$(bash "${REPO_ROOT}/scripts/meta/resolve/image/local.sh")"
if docker image inspect "${INFINITO_IMAGE}" >/dev/null 2>&1; then
	echo "==> node image: locally built ${INFINITO_IMAGE}"
else
	INFINITO_IMAGE="$(bash "${REPO_ROOT}/scripts/meta/resolve/image/ci.sh")"
	if [ -n "${INFINITO_IMAGE}" ]; then
		echo "==> node image: published ${INFINITO_IMAGE}"
	else
		echo "==> node image: unresolved, bootstrap will build it locally"
	fi
fi
export INFINITO_IMAGE

bash "${SCRIPT_DIR}/01_bootstrap.sh"

make setup

# shellcheck source=scripts/meta/env/load.sh
source scripts/meta/env/load.sh

if [ "${INFINITO_IP_FLAVOR}" = "standard" ]; then
	export INFINITO_IP6="${INFINITO_SWARM_MGR_IP6:?}"
	echo "==> standard flavor: the swarm inventory's ip6 is the manager's lab address ${INFINITO_IP6}"
fi

: "${INFINITO_IP_FLAVOR_FROM?INFINITO_IP_FLAVOR_FROM must be set, empty for a drill without a flavor switch}"
: "${INFINITO_IP_FLAVOR_TO?INFINITO_IP_FLAVOR_TO must be set, empty for a drill without a flavor switch}"
_final_flavor="${INFINITO_IP_FLAVOR}"
if [ -n "${INFINITO_IP_FLAVOR_TO}" ]; then
	_final_flavor="${INFINITO_IP_FLAVOR_TO}"
	if [ -n "${INFINITO_SWARM_PART}" ]; then
		echo "[ERROR] A flavor switch happens in the update pass and needs a whole row, not the '${INFINITO_SWARM_PART}' job of a split one" >&2
		exit 2
	fi
	echo "==> flavor switch: ${INFINITO_IP_FLAVOR_FROM} first, then ${INFINITO_IP_FLAVOR_TO} with --migrate"
fi

: "${INFINITO_UPGRADE_FROM?INFINITO_UPGRADE_FROM must be set, empty for a drill without an upgrade}"
if [ -n "${INFINITO_UPGRADE_FROM}" ]; then
	if [ "${INFINITO_IP_FLAVOR}" != "legacy" ] || [ -n "${INFINITO_IP_FLAVOR_TO}" ]; then
		echo "[ERROR] An upgrade from ${INFINITO_UPGRADE_FROM} compares the legacy render of the release; set INFINITO_IP_FLAVOR=legacy without a flavor switch" >&2
		exit 2
	fi
	if [ "${INFINITO_SWARM_VPN:-}" = "true" ]; then
		echo "[ERROR] An upgrade from ${INFINITO_UPGRADE_FROM} runs on the direct transport; the drill does not rebuild the release's mesh" >&2
		exit 2
	fi
	case "${variant:-}" in
	'' | *[!0-9]*)
		echo "[ERROR] An upgrade deploys one pinned variant, not '${variant:-}'; set variant=<index>" >&2
		exit 2
		;;
	esac
fi

# Prints: the seconds the next matrix run may take, capped to hold the sweep deadline
matrix_timeout() {
	local seconds="$((INFINITO_SWARM_STEP_TIMEOUT_MINUTES * 60))" under_governor
	if [ -n "${INFINITO_CI_DISTRO_DEADLINE_EPOCH:-}" ]; then # nocheck: distros.sh computes this epoch from the sweep budget at run time; a static default would be a stale timestamp
		under_governor="$((INFINITO_CI_DISTRO_DEADLINE_EPOCH - $(date +%s) - INFINITO_SWARM_TEARDOWN_RESERVE_SECONDS))" # nocheck: run-time state, not a configurable default
		if [ "${under_governor}" -le 0 ]; then
			echo "[ERROR] no budget left under the sweep governor for the matrix deploy" >&2
			return 2
		fi
		if [ "${under_governor}" -lt "${seconds}" ]; then
			echo "==> matrix: capping the deploy at ${under_governor}s of ${seconds}s to hold the sweep deadline" >&2
			seconds="${under_governor}"
		fi
	fi
	echo "${seconds}"
}

# Param: $1 INFINITO_UPGRADE_FROM of the matrix run: empty for the release and for a drill without an upgrade
# Param: $2.. extra arguments of the matrix
matrix_run() {
	local seconds matrix_cmd upgrade="${1}"
	shift
	seconds="$(matrix_timeout)" || return
	matrix_cmd=(env "INFINITO_UPGRADE_FROM=${upgrade}" timeout "${seconds}" python3 -m utils.tests.swarm.matrix "$@")
	if [ "$(id -u)" -ne 0 ]; then
		matrix_cmd=(
			sudo --preserve-env="$(compgen -e | paste -sd, -)" env
			"PATH=$PATH"
			"HOME=$HOME"
			"SWARM_NAME=${SWARM_NAME:-}"
			"INFINITO_DISTRO=${INFINITO_DISTRO}"
			"INFINITO_IMAGE=${INFINITO_IMAGE:-}"
			"MGR=${MGR}"
			"MGR_IP=${MGR_IP}"
			"NFS_IP=${NFS_IP}"
			"variant=${variant:-}"
			"disable=${disable:-}"
			"network=${network:-}"
			"INFINITO_SWARM_VPN=${INFINITO_SWARM_VPN:-}"
			"INFINITO_IP_FLAVOR_FROM=${INFINITO_IP_FLAVOR_FROM:-}"
			"INFINITO_IP_FLAVOR_TO=${INFINITO_IP_FLAVOR_TO:-}"
			"${matrix_cmd[@]}"
		)
	fi
	"${matrix_cmd[@]}"
}

if [ -n "${INFINITO_UPGRADE_FROM}" ]; then
	# shellcheck source=scripts/tests/deploy/utils/upgrade.sh
	. "${REPO_ROOT}/scripts/tests/deploy/utils/upgrade.sh"
	echo "==> upgrade: the matrix of ${INFINITO_UPGRADE_FROM}, the release this commit upgrades"
	upgrade_run matrix_run ""
	_parity_dir="$(mktemp -d)"
	echo "==> upgrade: networks of ${INFINITO_UPGRADE_FROM} on every node"
	upgrade_swarm_networks | tee "${_parity_dir}/networks-before"
	upgrade_swarm_stack_files "${_parity_dir}/stacks-before"
	_volumes_before="$(upgrade_swarm_volumes)"
	if [ -z "${_volumes_before}" ]; then
		echo "[ERROR] ${INFINITO_UPGRADE_FROM} left no named volume on the nodes for the upgrade to keep" >&2
		exit 1
	fi
	echo "==> upgrade: this commit over the inventory of ${INFINITO_UPGRADE_FROM}"
	matrix_run "${INFINITO_UPGRADE_FROM}" --part "${INFINITO_SWARM_PART}" | tee "${_parity_dir}/deploy.log"
	echo "==> upgrade: networks after the migration from ${INFINITO_UPGRADE_FROM}"
	upgrade_swarm_networks | tee "${_parity_dir}/networks-after"
	upgrade_swarm_stack_files "${_parity_dir}/stacks-after"
	_volumes_lost="$(comm -23 <(printf '%s\n' "${_volumes_before}") <(upgrade_swarm_volumes))"
	if [ -n "${_volumes_lost}" ]; then
		echo "[ERROR] The upgrade from ${INFINITO_UPGRADE_FROM} lost or recreated these named volumes:" >&2
		echo "${_volumes_lost}" >&2
		exit 1
	fi
	echo "==> upgrade: the upgrade from ${INFINITO_UPGRADE_FROM} kept all $(wc -l <<<"${_volumes_before}") named volumes of the nodes"
	echo "==> upgrade: rendered files of this commit against ${INFINITO_UPGRADE_FROM}"
	python3 -m cli.meta.ci.upgrade.parity \
		--log "${_parity_dir}/deploy.log" \
		--networks-before "${_parity_dir}/networks-before" \
		--networks-after "${_parity_dir}/networks-after" \
		--allow "${REPO_ROOT}/cli/meta/ci/upgrade/parity/allow.yml" \
		--stacks-before "${_parity_dir}/stacks-before" \
		--stacks-after "${_parity_dir}/stacks-after"
elif [ -n "${INFINITO_MIGRATION_BASELINE:-}" ]; then
	# shellcheck source=scripts/tests/deploy/utils/migration.sh
	. "${REPO_ROOT}/scripts/tests/deploy/utils/migration.sh"
	cluster_domain="${INFINITO_DOMAIN:?INFINITO_DOMAIN is required}"
	baseline_matrix() {
		export INFINITO_DOMAIN="${cluster_domain}"
		make setup && bash "${SCRIPT_DIR}/../utils/node_src.sh" "${PWD}" && matrix_run ""
	}
	upgrade_matrix() {
		bash "${SCRIPT_DIR}/../utils/node_src.sh" "${REPO_ROOT}" && matrix_run "" --migration-upgrade --part "${INFINITO_SWARM_PART}"
	}
	migration_pass1 "${APP_ID}" baseline_matrix
	if [ -n "${INFINITO_MIGRATION_BASELINE:-}" ]; then
		migration_pass2 upgrade_matrix
	else
		matrix_run "" --part "${INFINITO_SWARM_PART}"
	fi
else
	matrix_run "" --part "${INFINITO_SWARM_PART}"
fi

# shellcheck source=scripts/tests/deploy/utils/ipv6.sh
. "${REPO_ROOT}/scripts/tests/deploy/utils/ipv6.sh"
if [ "${_final_flavor}" = "legacy" ] && [ -n "${INFINITO_IP_FLAVOR_FROM}" ]; then
	for _node in "${MGR}" "${WRK1}" "${WRK2}"; do
		echo "==> switch to legacy: no network or container of ${_node} keeps IPv6"
		ipv6_absent "${_node}"
	done
fi
if [ "${_final_flavor}" = "standard" ]; then
	_glibc_client="$(bash "${REPO_ROOT}/scripts/meta/resolve/image/service_ref.sh" sys-svc-container ipv6-glibc-client mirror)"
	_musl_client="$(bash "${REPO_ROOT}/scripts/meta/resolve/image/service_ref.sh" sys-svc-container ipv6-musl-client mirror)"
	for _node in "${MGR}" "${WRK1}" "${WRK2}"; do
		echo "==> standard flavor: networks and IPv6 firewall of ${_node}"
		ipv6_networks "${_node}"
		ipv6_firewall "${_node}"
		echo "==> standard flavor: listeners of the dual-stack containers on ${_node}"
		ipv6_listeners "${_node}" | python3 -m cli.meta.ci.ipv6.listeners
		echo "==> standard flavor: glibc and musl clients of the dual-stack containers on ${_node}"
		python3 -m cli.meta.ci.ipv6.reachability --container "${_node}" \
			--glibc-client "${_glibc_client}" --musl-client "${_musl_client}"
	done
	echo "==> standard flavor: what the overlay DNS returns for each service name"
	ipv6_service_dns "${MGR}" "${_glibc_client}"
	echo "==> standard flavor: a port scan of both lab addresses of the edge ${MGR}"
	python3 -m cli.meta.ci.ipv6.portscan --container "${MGR}" --client "${_musl_client}" --edge
fi

bash "${SCRIPT_DIR}/05_seed_content.sh"
bash "${SCRIPT_DIR}/06_drain_worker.sh"
bash "${SCRIPT_DIR}/07_assert_state.sh"
bash "${SCRIPT_DIR}/08_assert_proxy_page.sh"

echo "==> swarm drill complete: app=${APP_ID} distro=${INFINITO_DISTRO}"
