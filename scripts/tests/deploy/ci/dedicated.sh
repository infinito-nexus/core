#!/usr/bin/env bash
set -euo pipefail

# Deploy one app on one distro: bring the stack up, init the inventory (one folder
# per meta/variants.yml round), deploy --full-cycle (sync + async per variant), then
# always remove the stack so the next distro starts fresh.
#
# Required env:
#   INFINITO_DISTRO="arch|debian|ubuntu|fedora|centos"
#   INFINITO_INVENTORY_DIR="/path/to/inventory"
#   INFINITO_UPGRADE_FROM="<ref>|"  a commit or branch of origin deploys first and this
#                    commit deploys over it with --migrate, keeping every named volume and
#                    rendering every file as the release did, apart from the subnet moves
#                    and cli/meta/ci/upgrade/parity/allow.yml; needs one pinned variant and
#                    skips the recover drill; empty = none
#   INFINITO_IP_FLAVOR="legacy|standard"  legacy keeps the repository's NETWORK_IP_FAMILIES;
#                    standard bakes [ipv6, ipv4] into host_vars next to the provisioned
#                    NETWORK_ULA_PREFIX, on a stack compose/ipv6.override.yml made dual-stack,
#                    prints the inner docker's IPv6 NAT, and fails when a dual-stack container
#                    listens on IPv4 without an IPv6 twin or a glibc client does not reach it
#                    over IPv6 or a musl client not over IPv4
#   INFINITO_IP_FLAVOR_FROM="legacy|standard|"  the flavor the first deploy bakes in before
#                    the full cycle switches to INFINITO_IP_FLAVOR_TO with --migrate, keeping
#                    every named volume and the IPv4 subnet of every network; needs
#                    INFINITO_IP_FLAVOR=standard, one pinned variant and no upgrade, and
#                    skips the recover drill; empty = none
#   INFINITO_IP_FLAVOR_TO="legacy|standard|"  the flavor of the full cycle, which the probes
#                    check: the IPv6 probes for standard, no IPv6 left for legacy; empty = none
#
# Optional env:
#   PYTHON="python3"
#   variant="<csv>"  pin to one or more matrix rounds, e.g. "2" or "0,1,2"
#                    (the runner-split bundle from CI discovery); empty = all
#   INFINITO_MIGRATION_BASELINE="<tag>"  migration pass 2 after a baseline deploy of <tag>,
#                    with --migrate, which moves the networks of the release

: "${INFINITO_DISTRO:?INFINITO_DISTRO must be set (e.g. arch)}"
: "${INFINITO_INVENTORY_DIR:?INFINITO_INVENTORY_DIR must be set}"
: "${INFINITO_DOCKER_VOLUME:?INFINITO_DOCKER_VOLUME must be set}"
: "${INFINITO_UPGRADE_FROM?INFINITO_UPGRADE_FROM must be set, empty for a deploy without upgrade}"
: "${INFINITO_IP_FLAVOR:?INFINITO_IP_FLAVOR must be set (legacy or standard)}"
: "${INFINITO_IP_FLAVOR_FROM?INFINITO_IP_FLAVOR_FROM must be set, empty for a deploy without a flavor switch}"
: "${INFINITO_IP_FLAVOR_TO?INFINITO_IP_FLAVOR_TO must be set, empty for a deploy without a flavor switch}"

case "${INFINITO_IP_FLAVOR}" in
legacy | standard) ;;
*)
	echo "[ERROR] INFINITO_IP_FLAVOR must be legacy or standard, not '${INFINITO_IP_FLAVOR}'" >&2
	exit 2
	;;
esac

_first_flavor="${INFINITO_IP_FLAVOR}"
_final_flavor="${INFINITO_IP_FLAVOR}"
if [[ -n "${INFINITO_IP_FLAVOR_FROM}${INFINITO_IP_FLAVOR_TO}" ]]; then
	if [[ "${INFINITO_IP_FLAVOR_FROM}" == "${INFINITO_IP_FLAVOR_TO}" ]]; then
		echo "[ERROR] INFINITO_IP_FLAVOR_FROM and INFINITO_IP_FLAVOR_TO both name '${INFINITO_IP_FLAVOR_TO}'; a switch needs two flavors" >&2
		exit 2
	fi
	if [[ "${INFINITO_IP_FLAVOR}" != "standard" ]]; then
		echo "[ERROR] A flavor switch needs the dual-stack stack of INFINITO_IP_FLAVOR=standard" >&2
		exit 2
	fi
	if [[ -n "${INFINITO_UPGRADE_FROM}" ]]; then
		echo "[ERROR] A flavor switch and an upgrade from ${INFINITO_UPGRADE_FROM} do not combine" >&2
		exit 2
	fi
	_first_flavor="${INFINITO_IP_FLAVOR_FROM}"
	_final_flavor="${INFINITO_IP_FLAVOR_TO}"
fi

case "${_first_flavor}" in
legacy) _init_vars='{}' ;;
standard) _init_vars='{"NETWORK_IP_FAMILIES": ["ipv6", "ipv4"]}' ;;
*)
	echo "[ERROR] INFINITO_IP_FLAVOR_FROM must be legacy or standard, not '${_first_flavor}'" >&2
	exit 2
	;;
esac
case "${_final_flavor}" in
legacy) _final_families='["ipv4"]' ;;
standard) _final_families='["ipv6", "ipv4"]' ;;
*)
	echo "[ERROR] INFINITO_IP_FLAVOR_TO must be legacy or standard, not '${_final_flavor}'" >&2
	exit 2
	;;
esac

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../../../.." && pwd)"
# shellcheck source=/dev/null
source <(grep -E '^INFINITO_(PLAYWRIGHT_REPORTS_BASE_DIR|RESCUE_DIAGNOSTICS_DIR|RESCUE_DIAGNOSTICS_BASE|DNS53_SAMPLER_LOG|SRC_DIR)=' "${REPO_ROOT}/.env")
: "${INFINITO_RESCUE_DIAGNOSTICS_BASE:?INFINITO_RESCUE_DIAGNOSTICS_BASE must be set}"
# shellcheck source=scripts/tests/deploy/utils/rescue/window.sh
. "${REPO_ROOT}/scripts/tests/deploy/utils/rescue/window.sh"
# shellcheck source=scripts/tests/deploy/utils/upgrade.sh
. "${REPO_ROOT}/scripts/tests/deploy/utils/upgrade.sh"
# shellcheck source=scripts/tests/deploy/utils/ipv6.sh
. "${REPO_ROOT}/scripts/tests/deploy/utils/ipv6.sh"

apps=""

usage() {
	cat <<'EOF'
Usage:
  INFINITO_DISTRO=<distro> INFINITO_INVENTORY_DIR=<dir> INFINITO_DOCKER_VOLUME=<abs_path> \
    scripts/tests/deploy/ci/dedicated.sh \  # nocheck: self-path-reference
    --apps <app_ids>
EOF
}

while [[ $# -gt 0 ]]; do
	case "$1" in
	--apps)
		apps="${2:-}"
		shift 2
		;;
	-h | --help)
		usage
		exit 0
		;;
	*)
		echo "[ERROR] Unknown argument: $1" >&2
		usage
		exit 2
		;;
	esac
done
[[ -n "${apps}" ]] || {
	echo "[ERROR] --apps is required" >&2
	usage
	exit 2
}

cd "${REPO_ROOT}"

echo "=== distro=${INFINITO_DISTRO} app=${apps} (debug always on) ==="

cleanup() {
	rc=$?

	local _inv_parent
	_inv_parent="$(dirname "${INFINITO_INVENTORY_DIR}")"
	echo ">>> Copying generated inventory from ${INFINITO_CONTAINER} to host ${_inv_parent}"
	mkdir -p "${_inv_parent}"
	# nocheck: container-cp - container-to-host extraction on the CI host itself
	docker cp "${INFINITO_CONTAINER}:${_inv_parent}/." "${_inv_parent}/" 2>/dev/null || true # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error

	local _playwright_host_dir="/tmp/playwright-artifacts/${INFINITO_DISTRO}/${apps}"
	mkdir -p "${_playwright_host_dir}"
	echo ">>> Copying Playwright artifacts from ${INFINITO_CONTAINER} to ${_playwright_host_dir}"
	# nocheck: container-cp - container-to-host extraction on the CI host itself
	docker cp "${INFINITO_CONTAINER}:${INFINITO_PLAYWRIGHT_REPORTS_BASE_DIR}/." \
		"${_playwright_host_dir}" 2>/dev/null || true # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error
	find "${_playwright_host_dir}" -name '.masked.*' -type f -delete ||
		echo ">>> Could not drop every .masked.* file from ${_playwright_host_dir}, cleanup goes on" >&2

	local _rescue_host_dir="${INFINITO_RESCUE_DIAGNOSTICS_BASE}/${INFINITO_DISTRO}/${apps}"
	mkdir -p "${_rescue_host_dir}"
	local rescue_secs rescue_until
	rescue_window 1500
	echo ">>> Capturing rescue diagnostics inside ${INFINITO_CONTAINER} (recursive DiD snapshot) before teardown removes it"
	timeout --foreground "${rescue_secs}" docker exec \
		-e "INFINITO_RESCUE_DIAGNOSTICS_DIR=${INFINITO_RESCUE_DIAGNOSTICS_DIR}" \
		-e "INFINITO_DNS53_SAMPLER_LOG=${INFINITO_DNS53_SAMPLER_LOG}" \
		-e "RESCUE_DEADLINE=${rescue_until}" \
		"${INFINITO_CONTAINER}" \
		python3 /opt/src/infinito/utils/diagnostics/container.py \
		"${apps}" "compose post-deploy failure" 2>/dev/null || true # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error
	echo ">>> Copying rescue diagnostics from ${INFINITO_CONTAINER} to ${_rescue_host_dir}"
	docker exec "${INFINITO_CONTAINER}" \
		tar -C "${INFINITO_RESCUE_DIAGNOSTICS_DIR}" -cf - . 2>/dev/null |
		tar -C "${_rescue_host_dir}" -xf - 2>/dev/null || true # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error

	local _did_id
	_did_id="$(docker inspect --format '{{.Id}}' "${INFINITO_CONTAINER}" 2>/dev/null)" || _did_id=""
	rescue_window 900
	echo ">>> Capturing rescue diagnostics on the CI host itself into ${_rescue_host_dir}/ci-host"
	INFINITO_RESCUE_DIAGNOSTICS_DIR="${_rescue_host_dir}/ci-host" \
		RESCUE_SEEN="${_did_id}" \
		RESCUE_DEADLINE="${rescue_until}" \
		timeout --foreground "${rescue_secs}" python3 "${REPO_ROOT}/utils/diagnostics/container.py" \
		"${apps}" "ci host at compose post-deploy failure" 2>/dev/null || true # nocheck: shell-or-true -- the collector exits 1 by contract so the caller cannot mistake a snapshot for a passing deploy

	bash scripts/tests/deploy/utils/rescue/index.sh "${_rescue_host_dir}"

	echo ">>> Removing stack for distro ${INFINITO_DISTRO} (fresh start for next distro)"
	"${PYTHON}" -m cli.administration.deploy.development down || true # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error

	echo ">>> HARD cleanup (containers/volumes/networks/images/build-cache)"
	echo ">>> Docker disk usage before HARD cleanup"
	docker system df || true # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error

	_cleanup_project="${COMPOSE_PROJECT_NAME:-}"
	if [[ -n "${_cleanup_project}" ]]; then
		mapfile -t ids < <(docker ps -aq --filter "label=com.docker.compose.project=${_cleanup_project}" || true)
	else
		mapfile -t ids < <(docker ps -aq || true)
	fi
	if ((${#ids[@]} > 0)); then
		docker rm -f "${ids[@]}" >/dev/null 2>&1 || true # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error
	fi

	docker network prune -f >/dev/null 2>&1 || true # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error

	docker volume prune -f >/dev/null 2>&1 || true # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error

	docker container prune -f >/dev/null 2>&1 || true # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error

	if [[ "${INFINITO_PRESERVE_DOCKER_CACHE}" != "true" ]]; then
		docker image prune -af >/dev/null 2>&1 || true   # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error
		docker buildx prune -af >/dev/null 2>&1 || true  # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error
		docker builder prune -af >/dev/null 2>&1 || true # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error
	else
		if [[ -n "${INFINITO_IMAGE:-}" ]]; then
			_image_repo="${INFINITO_IMAGE%%:*}"
			mapfile -t _old_ci_images < <(
				docker images --format "{{.Repository}}:{{.Tag}}" |
					grep "^${_image_repo}:ci-" |
					grep -vxF "${INFINITO_IMAGE}" ||
					true
			)
			if ((${#_old_ci_images[@]} > 0)); then
				echo ">>> Pruning ${#_old_ci_images[@]} stale CI image(s) for ${_image_repo}"
				docker rmi "${_old_ci_images[@]}" >/dev/null 2>&1 || true # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error
			fi
		fi
	fi

	if [[ "${INFINITO_PRESERVE_DOCKER_CACHE}" == "true" ]]; then
		echo ">>> INFINITO_PRESERVE_DOCKER_CACHE=true — keeping Docker root for next distro: ${INFINITO_DOCKER_VOLUME}"
	elif [[ -n "${INFINITO_DOCKER_VOLUME:-}" ]]; then
		if [[ "${INFINITO_DOCKER_VOLUME}" == /* ]]; then
			echo ">>> CI cleanup: wiping Docker root: ${INFINITO_DOCKER_VOLUME}"

			echo ">>> Pre-clean ownership/permissions (best-effort)"
			ls -ld "${INFINITO_DOCKER_VOLUME}" || true # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error

			echo ">>> Removing host docker volume dir: ${INFINITO_DOCKER_VOLUME}"
			sudo rm -rf "${INFINITO_DOCKER_VOLUME}" || true    # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error
			sudo mkdir -vp "${INFINITO_DOCKER_VOLUME}" || true # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error

			sudo chown -R "$(id -u):$(id -g)" "${INFINITO_DOCKER_VOLUME}" || true # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error

			echo ">>> Post-clean ownership/permissions (best-effort)"
			ls -ld "${INFINITO_DOCKER_VOLUME}" || true # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error
		else
			echo "[WARN] INFINITO_DOCKER_VOLUME is not an absolute path: '${INFINITO_DOCKER_VOLUME}' (skipping)"
		fi
	fi

	echo ">>> Removing root-owned Python bytecode from workspace"
	sudo find "${REPO_ROOT}" -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error
	sudo find "${REPO_ROOT}" -name "*.pyc" -delete 2>/dev/null || true                         # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error

	echo ">>> Docker disk usage after HARD cleanup"
	docker system df || true # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error
	echo ">>> HARD cleanup finished"

	if [[ -n "${_parity_dir}" ]]; then
		rm -rf "${_parity_dir}"
	fi
	return $rc
}
_parity_dir=""
trap cleanup EXIT

if [[ "${INFINITO_PRESERVE_DOCKER_CACHE}" == "true" && -z "${INFINITO_MIGRATION_BASELINE:-}" ]]; then
	_disk_pct=$(df --output=pcent / | tail -1 | tr -d ' %')
	if [[ "${_disk_pct}" -ge 70 && -n "${INFINITO_DOCKER_VOLUME:-}" && "${INFINITO_DOCKER_VOLUME}" == /* ]]; then
		echo ">>> Disk at ${_disk_pct}% — wiping full inner-Docker volume to reclaim space: ${INFINITO_DOCKER_VOLUME}"
		sudo rm -rf "${INFINITO_DOCKER_VOLUME}" || true                       # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error
		sudo mkdir -p "${INFINITO_DOCKER_VOLUME}" || true                     # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error
		sudo chown -R "$(id -u):$(id -g)" "${INFINITO_DOCKER_VOLUME}" || true # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error
	else
		echo ">>> Wiping inner-Docker volumes and container state: ${INFINITO_DOCKER_VOLUME}"
		sudo rm -rf "${INFINITO_DOCKER_VOLUME}/volumes" "${INFINITO_DOCKER_VOLUME}/containers" || true # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error
	fi
fi

echo ">>> Ensuring stack is up for distro ${INFINITO_DISTRO}"
"${PYTHON}" -m cli.administration.deploy.development up

_up_container="${INFINITO_CONTAINER:?INFINITO_CONTAINER is not set (run make dotenv)}"
docker exec "${_up_container}" install -m 755 \
	/opt/src/infinito/roles/sys-ca-selfsigned/files/shell/with-ca-trust.sh \
	/usr/bin/ca-trust-wrapper 2>/dev/null || true # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error

if [[ -n "${INFINITO_MIGRATION_BASELINE:-}" ]]; then
	_carried_inventory="$(dirname "${INFINITO_INVENTORY_DIR}")"
	echo ">>> Carrying the credentials of the ${INFINITO_MIGRATION_BASELINE} inventory into ${_up_container}: init rebuilds the rest around them"
	docker exec "${_up_container}" mkdir -p "${_carried_inventory}"
	# nocheck: container-cp - host-to-container handover of the baseline deploy's inventory on the CI host itself
	docker cp "${_carried_inventory}/." "${_up_container}:${_carried_inventory}/"
	_baseline_apps="$(docker exec -w "${INFINITO_SRC_DIR:?INFINITO_SRC_DIR must be set}" "${_up_container}" \
		python3 -m cli.meta.ci.carry.dropped "${INFINITO_INVENTORY_DIR}")"
	docker exec -w "${INFINITO_SRC_DIR}" "${_up_container}" \
		python3 -m cli.meta.ci.carry "${INFINITO_INVENTORY_DIR}"
fi

echo ">>> Starting the :53 sampler inside ${_up_container}"
docker exec -d \
	-e "INFINITO_DNS53_SAMPLER_LOG=${INFINITO_DNS53_SAMPLER_LOG:?INFINITO_DNS53_SAMPLER_LOG must be set (SPOT: group_vars/all/05_paths.yml FILE_DNS53_SAMPLER_LOG); regenerate .env}" \
	"${_up_container}" \
	sh /opt/src/infinito/scripts/tests/deploy/ci/dns53-sampler.sh

deploy_args=(
	--apps "${apps}"
	--inventory-dir "${INFINITO_INVENTORY_DIR}"
	--debug
)

echo ">>> DISK / DOCKER STATE BEFORE DEPLOY (distro=${INFINITO_DISTRO})"
df -h || true            # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error
docker system df || true # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error
echo ">>> END STATE BEFORE DEPLOY"

_init_args=(
	--apps "${apps}"
	--inventory-dir "${INFINITO_INVENTORY_DIR}"
)
if [[ "${INFINITO_PRESERVE_DOCKER_CACHE}" == "true" ]]; then
	_init_args+=(--force-storage-constrained false)
fi

_deploy_passthrough=()
if [[ -n "${INFINITO_UPGRADE_FROM}" ]]; then
	: "${variant:?An upgrade deploys one pinned variant; set variant=<index>}"
	if [[ ! "${variant}" =~ ^[0-9]+$ ]]; then
		echo "[ERROR] An upgrade deploys one pinned variant, not '${variant}'" >&2
		exit 2
	fi
	echo ">>> init and deploy ${INFINITO_UPGRADE_FROM}, the release this commit upgrades"
	upgrade_run "${PYTHON}" -m cli.administration.deploy.development init \
		"${_init_args[@]}" \
		--vars "${_init_vars}"
	upgrade_run "${PYTHON}" -m cli.administration.deploy.development deploy "${deploy_args[@]}"
	_parity_dir="$(mktemp -d)"
	echo ">>> networks of ${INFINITO_UPGRADE_FROM}"
	upgrade_networks | tee "${_parity_dir}/networks-before"
	_volumes_before="$(upgrade_volumes)"
	if [[ -z "${_volumes_before}" ]]; then
		echo "[ERROR] ${INFINITO_UPGRADE_FROM} left no named volume for the upgrade to keep" >&2
		exit 1
	fi
	export INFINITO_RECOVER_DRILL=false
	_deploy_passthrough=(-- --migrate)
fi
if [[ -n "${INFINITO_IP_FLAVOR_TO}" ]]; then
	: "${variant:?A flavor switch deploys one pinned variant; set variant=<index>}"
	if [[ ! "${variant}" =~ ^[0-9]+$ ]]; then
		echo "[ERROR] A flavor switch deploys one pinned variant, not '${variant}'" >&2
		exit 2
	fi
	echo ">>> init and deploy the ${_first_flavor} flavor, which the full cycle switches to ${_final_flavor}"
	"${PYTHON}" -m cli.administration.deploy.development init \
		"${_init_args[@]}" \
		--vars "${_init_vars}"
	"${PYTHON}" -m cli.administration.deploy.development deploy "${deploy_args[@]}"
	_switch_dir="$(mktemp -d)"
	echo ">>> networks of the ${_first_flavor} flavor"
	upgrade_networks | tee "${_switch_dir}/networks-before"
	_volumes_before="$(upgrade_volumes)"
	if [[ -z "${_volumes_before}" ]]; then
		echo "[ERROR] The ${_first_flavor} flavor left no named volume for the switch to keep" >&2
		exit 1
	fi
	export INFINITO_RECOVER_DRILL=false
	_deploy_passthrough=(-- --migrate -e "{\"NETWORK_IP_FAMILIES\": ${_final_families}}")
fi

if [[ "${INFINITO_TIMEOUT_MULTIPLIER}" -gt 1 ]]; then
	echo ">>> Scaling Ansible retries by ${INFINITO_TIMEOUT_MULTIPLIER}x (slow hardware detected)"
	docker exec \
		-e "INFINITO_TIMEOUT_MULTIPLIER=${INFINITO_TIMEOUT_MULTIPLIER}" \
		-e "INFINITO_REPO_ROOT=/opt/src/infinito" \
		"${_up_container}" \
		bash /opt/src/infinito/scripts/tests/deploy/ci/multiply-timeouts.sh
fi

if [[ -n "${INFINITO_MIGRATION_BASELINE:-}" ]]; then
	_init_vars="$("${PYTHON}" -m cli.meta.ci.carry.upgrade "${_init_vars}")"
	_deploy_passthrough=(-- --migrate)
fi

if [[ -z "${INFINITO_UPGRADE_FROM}" && -z "${INFINITO_IP_FLAVOR_TO}" ]]; then
	echo ">>> init inventory (${_first_flavor} flavor)"
	"${PYTHON}" -m cli.administration.deploy.development init \
		"${_init_args[@]}" \
		--vars "${_init_vars}"
fi

if [[ -n "${INFINITO_MIGRATION_BASELINE:-}" ]]; then
	_dropped_apps="$(docker exec -w "${INFINITO_SRC_DIR}" "${_up_container}" \
		python3 -m cli.meta.ci.carry.dropped "${INFINITO_INVENTORY_DIR}" --baseline "${_baseline_apps}")"
	if [[ -n "${_dropped_apps}" ]]; then
		echo ">>> Removing the apps only the ${INFINITO_MIGRATION_BASELINE} deploy took in: ${_dropped_apps}"
		apps="${_dropped_apps}" bash scripts/tests/deploy/local/purge/entity.sh
	fi
fi

echo ">>> deploy (PASS 1 + PASS 2 update per variant, --full-cycle)"
if [[ -n "${INFINITO_UPGRADE_FROM}" ]]; then
	"${PYTHON}" -m cli.administration.deploy.development deploy "${deploy_args[@]}" --full-cycle "${_deploy_passthrough[@]}" |
		tee "${_parity_dir}/deploy.log"
else
	"${PYTHON}" -m cli.administration.deploy.development deploy "${deploy_args[@]}" --full-cycle "${_deploy_passthrough[@]}"
fi

if [[ "${_final_flavor}" == "legacy" && -n "${INFINITO_IP_FLAVOR_FROM}" ]]; then
	echo ">>> switch to legacy: no network or container of the inner docker keeps IPv6"
	ipv6_absent "${INFINITO_CONTAINER}"
fi
if [[ "${_final_flavor}" == "standard" ]]; then
	_glibc_client="$(bash "${REPO_ROOT}/scripts/meta/resolve/image/service_ref.sh" sys-svc-container ipv6-glibc-client mirror)"
	_musl_client="$(bash "${REPO_ROOT}/scripts/meta/resolve/image/service_ref.sh" sys-svc-container ipv6-musl-client mirror)"
	if ipv6_inner_dockerd "${INFINITO_CONTAINER}"; then
		echo ">>> networks of the standard flavor"
		upgrade_networks
		echo ">>> IPv6 firewall of the inner docker"
		ipv6_firewall "${INFINITO_CONTAINER}"
		echo ">>> listeners of the dual-stack containers"
		ipv6_listeners "${INFINITO_CONTAINER}" | "${PYTHON}" -m cli.meta.ci.ipv6.listeners
		echo ">>> glibc and musl clients of the dual-stack containers"
		"${PYTHON}" -m cli.meta.ci.ipv6.reachability --container "${INFINITO_CONTAINER}" \
			--glibc-client "${_glibc_client}" --musl-client "${_musl_client}"
		echo ">>> another host with an injected route to the dual-stack networks"
		"${PYTHON}" -m cli.meta.ci.ipv6.isolation --container "${INFINITO_CONTAINER}" --client "${_musl_client}"
		echo ">>> an external IPv6 client relaying mail through the SMTP publish"
		"${PYTHON}" -m cli.meta.ci.ipv6.relay --container "${INFINITO_CONTAINER}" --client "${_musl_client}" \
			--recipient relay-probe@infinito.nexus
	else
		echo ">>> NOTE no dockerd in ${INFINITO_CONTAINER} (non-stack role deploy): it holds no network, container or publish to probe, the port scan still runs"
	fi
	echo ">>> a port scan of both addresses of the infinito container from the outer network"
	"${PYTHON}" -m cli.meta.ci.ipv6.portscan --container "${INFINITO_CONTAINER}" --client "${_musl_client}"
fi

if [[ -n "${INFINITO_IP_FLAVOR_TO}" ]]; then
	echo ">>> networks after the switch to ${_final_flavor}"
	upgrade_networks | tee "${_switch_dir}/networks-after"
	_volumes_lost="$(comm -23 <(printf '%s\n' "${_volumes_before}") <(upgrade_volumes))"
	if [[ -n "${_volumes_lost}" ]]; then
		echo "[ERROR] The switch to ${_final_flavor} lost or recreated these named volumes:" >&2
		echo "${_volumes_lost}" >&2
		exit 1
	fi
	echo ">>> The switch to ${_final_flavor} kept all $(wc -l <<<"${_volumes_before}") named volumes"
	_ipv4_moved="$(comm -23 <(ipv4_subnets <"${_switch_dir}/networks-before") <(ipv4_subnets <"${_switch_dir}/networks-after"))"
	if [[ -n "${_ipv4_moved}" ]]; then
		echo "[ERROR] The switch to ${_final_flavor} removed these networks or moved their IPv4 subnets:" >&2
		echo "${_ipv4_moved}" >&2
		exit 1
	fi
	echo ">>> The switch to ${_final_flavor} kept the IPv4 subnets of all $(wc -l <"${_switch_dir}/networks-before") networks"
fi

if [[ -n "${INFINITO_UPGRADE_FROM}" ]]; then
	echo ">>> networks after the migration from ${INFINITO_UPGRADE_FROM}"
	upgrade_networks | tee "${_parity_dir}/networks-after"
	_volumes_lost="$(comm -23 <(printf '%s\n' "${_volumes_before}") <(upgrade_volumes))"
	if [[ -n "${_volumes_lost}" ]]; then
		echo "[ERROR] The upgrade from ${INFINITO_UPGRADE_FROM} lost or recreated these named volumes:" >&2
		echo "${_volumes_lost}" >&2
		exit 1
	fi
	echo ">>> The upgrade from ${INFINITO_UPGRADE_FROM} kept all $(wc -l <<<"${_volumes_before}") named volumes"
	echo ">>> rendered files of this commit against ${INFINITO_UPGRADE_FROM}"
	"${PYTHON}" -m cli.meta.ci.upgrade.parity \
		--log "${_parity_dir}/deploy.log" \
		--networks-before "${_parity_dir}/networks-before" \
		--networks-after "${_parity_dir}/networks-after" \
		--allow "${REPO_ROOT}/cli/meta/ci/upgrade/parity/allow.yml"
fi

echo ">>> DISK / DOCKER STATE AFTER DEPLOY (before cleanup, distro=${INFINITO_DISTRO})"
df -h || true            # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error
docker system df || true # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error
echo ">>> END STATE AFTER DEPLOY"
