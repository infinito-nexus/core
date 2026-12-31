#!/usr/bin/env bash
# shellcheck disable=SC2016  # awk programs and the baseline's own lines stay literal
# Param: $1  list: print the name of every compat fixup, one per line
#            apply: run every image compat fixup against the filesystem root in $2
#            checkout: run every checkout compat fixup against the baseline checkout in $2
# Param: $2  apply: filesystem root to fix, "/" inside the image build
#            checkout: root of the baseline release checkout migration pass 1 deploys
set -euo pipefail

COMPAT_FIXUPS=(
	arch-pacman-download-user
)

COMPAT_CHECKOUT_FIXUPS=(
	baseline-test-stages-off
	baseline-stack-volumes-kept
	baseline-node-kept
	baseline-leaf-akid
	baseline-pins-fixed
	baseline-single-pass
	baseline-bridge-mtu
	baseline-created-bridge-mtu
	baseline-collections-from-git
	baseline-instagram-bridge
	baseline-matomo-alone
	baseline-weblate-apart
)

COMPAT_DOWN_DIR="cli/administration/deploy/development"
COMPAT_DOWN_VOLUMES='"down", "--remove-orphans", "-v"'

COMPAT_NODE_TEARDOWN="scripts/tests/deploy/ci/dedicated.sh"
COMPAT_NODE_DOWN='"${PYTHON}" -m cli.administration.deploy.development down'
COMPAT_NODE_COMMIT=(
	'	echo ">>> [compat] baseline-node-kept: committing the rootfs of ${INFINITO_CONTAINER} onto ${INFINITO_IMAGE} for migration pass 2"'
	'	((rc != 0)) || docker commit "${INFINITO_CONTAINER}" "${INFINITO_IMAGE}" >/dev/null || rc=$?'
)

COMPAT_NODE_DEPLOY='deploy "${deploy_args[@]}"'
COMPAT_NODE_FULL_CYCLE=" --full-cycle"
COMPAT_SWARM_BENCH="utils/tests/swarm/matrix.py"
COMPAT_SWARM_DRILL="        if rc == 0 and drills:"
COMPAT_SWARM_NEXT_ROUND=(
	"        if rc == 0:"
	"            continue"
)

COMPAT_LEAF_CONF="roles/sys-front-tls-selfsigned/tasks/00_core.yml"
COMPAT_LEAF_SIGN="roles/sys-front-tls-selfsigned/tasks/01_generate_leaf.yml"
COMPAT_LEAF_EXT=(
	"[ leaf_ext ]"
	"subjectAltName         = @alt_names"
	"subjectKeyIdentifier   = hash"
	"authorityKeyIdentifier = keyid:always"
)

COMPAT_PINS=(
	'web-app-discourse|  ref: main|  ref: 775903891a8c34e87de66f747bd98ea48fa32eff'
	'web-app-mediawiki|  version: "1.46"|  version: "1.46.2"'
)

COMPAT_NETWORKS="plugins/lookup/compose_networks.py"
COMPAT_NETWORKS_MTU=(
	'        mtu = resolve_var(ctx.templar, ctx.vars.get("SYS_DOCKER_DAEMONM_MTU"))'
	'        if mtu and "    driver: bridge" in blocks[0].splitlines():'
	"            blocks[0] += f'    driver_opts:\n      com.docker.network.driver.mtu: \"{mtu}\"\n'"
	'        return blocks'
)

COMPAT_CREATE="roles/sys-svc-compose/tasks/utils/network/create.yml"
COMPAT_CREATE_BRIDGE="roles/sys-svc-compose/tasks/utils/network/create/bridge.yml"
COMPAT_CREATE_TASK="✅ Ensure docker bridge network for '{{ network_role_id }}' exists"
COMPAT_CREATE_NAME='      - "{{ network_role_id | entity_name }}"'
COMPAT_CREATE_MTU=(
	'      - --opt'
	'      - "com.docker.network.driver.mtu={{ SYS_DOCKER_DAEMONM_MTU | default(1500) }}"'
)

COMPAT_RUNNER_IMAGE="roles/web-app-matrix/files/flavor/ansible/runner/Dockerfile"
COMPAT_COLLECTIONS_INSTALL='^RUN ansible-galaxy collection install [^-]'
COMPAT_COLLECTIONS_DEPENDENCY="community.library_inventory_filtering_v1"
COMPAT_COLLECTIONS_PINS="requirements/requirements.git.yml"

COMPAT_BRIDGE_VARS="roles/web-app-matrix/templates/flavor/ansible/vars.yml.j2"
COMPAT_BRIDGE_LOOP='{% for bridge_addon in MATRIX_BRIDGE_ADDONS %}'
COMPAT_BRIDGE_VERSION="matrix_bridge_mautrix_meta_instagram_version:"
COMPAT_BRIDGE_PIN="roles/web-app-matrix/meta/addons/mautrix-meta.yml"

COMPAT_MATOMO_SERVICES="roles/web-app-matomo/meta/services.yml"
COMPAT_MATOMO_LOCK="roles/web-app-matomo/files/shell/first_start.sh"
COMPAT_MATOMO_NAME="  name: matomo"

COMPAT_TRANSLATE_VARIANTS="roles/web-svc-translate/meta/variants.yml"

COMPAT_TEST_GATES=(
	"tasks/stages/02_server.yml:test-e2e-playwright"
	"tasks/stages/03_destructor.yml:test-e2e-cli"
)

# Param: $1 filesystem root
compat_arch_pacman_download_user() {
	local conf="${1%/}/etc/pacman.conf"
	[[ -f "${conf}" ]] || return 0
	grep -qxF DisableSandbox "${conf}" || return 0
	sed -i 's/^DownloadUser[[:space:]]*=/#DownloadUser =/' "${conf}"
}

# Param: $1 - file rewritten in place by awk
# Param: $2 - error printed when awk exits non-zero
# Param: $3 - awk arguments from here on, the program last
_compat_rewrite() {
	local file="$1" message="$2" patched
	shift 2
	patched="$(mktemp)"
	if ! awk "$@" "${file}" >"${patched}"; then
		rm -f "${patched}"
		echo "[compat] ${message}" >&2
		return 1
	fi
	cat "${patched}" >"${file}"
	rm -f "${patched}"
}

# Param: $1 stage file
# Param: $2 test role whose every include, with its when: on the next line, turns off
_compat_gate_off() {
	_compat_rewrite "$1" "no when: gate under the $2 include in $1" -v role="$2" '
		armed && /^[[:space:]]*when: / { sub(/when: .*/, "when: false"); done++ }
		{ armed = 0 }
		$0 ~ "^[[:space:]]*name: \"?" role "\"?$" { armed = 1; found++ }
		{ print }
		END { exit found && done == found ? 0 : 1 }
	'
}

# Param: $1 meta/services.yml of the test role, absent for a role without one
# Param: $2 test role whose required_by block is dropped
_compat_required_by_off() {
	[[ -f "$1" ]] || return 0
	_compat_rewrite "$1" "cannot drop the required_by of $2 in $1" -v role="$2" '
		match($0, /^[^[:space:]#][^:]*:/) { owner = substr($0, 1, RLENGTH - 1) }
		dropping && (/^[[:space:]]*$/ || match($0, /^[[:space:]]*/) && RLENGTH > depth) { next }
		{ dropping = 0 }
		owner == role && match($0, /^[[:space:]]+required_by:/) { depth = RLENGTH - length("required_by:"); dropping = 1; next }
		{ print }
	'
}

# Param: $1 baseline checkout root
compat_baseline_test_stages_off() {
	local gate role
	for gate in "${COMPAT_TEST_GATES[@]}"; do
		role="${gate#*:}"
		_compat_gate_off "${1%/}/${gate%%:*}" "${role}"
		_compat_required_by_off "${1%/}/roles/${role}/meta/services.yml" "${role}"
	done
}

# Param: $1 - baseline checkout root
compat_baseline_stack_volumes_kept() {
	local dir="${1%/}/${COMPAT_DOWN_DIR}"
	local -a files
	mapfile -t files < <(grep -rlF --include='*.py' "${COMPAT_DOWN_VOLUMES}" "${dir}")
	if ((${#files[@]} == 0)); then
		echo "[compat] no ${COMPAT_DOWN_VOLUMES} teardown under ${dir}" >&2
		return 1
	fi
	sed -i 's/"down", "--remove-orphans", "-v"/"down", "--remove-orphans"/' "${files[@]}"
}

# Param: $1 - baseline checkout root
compat_baseline_node_kept() {
	local file="${1%/}/${COMPAT_NODE_TEARDOWN}"
	_compat_rewrite "${file}" "no single ${COMPAT_NODE_DOWN} teardown in ${file}" \
		-v anchor="${COMPAT_NODE_DOWN}" -v commit="$(printf '%s\n' "${COMPAT_NODE_COMMIT[@]}")" '
		index($0, anchor) { print commit; done++ }
		{ print }
		END { exit done == 1 ? 0 : 1 }
	'
}

# Param: $1 - baseline checkout root
compat_baseline_leaf_akid() {
	local conf="${1%/}/${COMPAT_LEAF_CONF}" sign="${1%/}/${COMPAT_LEAF_SIGN}"
	if [[ ! -f "${conf}" ]] || grep -qF "${COMPAT_LEAF_EXT[0]}" "${conf}"; then
		echo "[compat] baseline-leaf-akid: ${COMPAT_LEAF_CONF} is gone or signs with ${COMPAT_LEAF_EXT[0]} already; drop this fixup" >&2
		return 0
	fi
	_compat_rewrite "${conf}" "no [ req_ext ] subjectAltName in ${conf}" \
		-v ext="$(printf '%s\n' "${COMPAT_LEAF_EXT[@]}")" '
		pending && /subjectAltName/ {
			print; print ""
			n = split(ext, lines, "\n")
			for (i = 1; i <= n; i++) print indent lines[i]
			pending = 0; done++; next
		}
		/^[[:space:]]*\[ req_ext \]$/ { indent = substr($0, 1, index($0, "[") - 1); pending = 1 }
		{ print }
		END { exit done == 1 ? 0 : 1 }
	'
	_compat_rewrite "${sign}" "no single -extensions req_ext in ${sign}" '
		armed && /^[[:space:]]*- req_ext$/ { sub(/req_ext$/, "leaf_ext"); done++ }
		{ armed = ($0 ~ /^[[:space:]]*- -extensions$/) }
		{ print }
		END { exit done == 1 ? 0 : 1 }
	'
}

# Param: $1 - baseline checkout root
compat_baseline_pins_fixed() {
	local pin role moving fixed file
	for pin in "${COMPAT_PINS[@]}"; do
		IFS='|' read -r role moving fixed <<<"${pin}"
		file="${1%/}/roles/${role}/meta/services.yml"
		[[ ! -f "${file}" ]] || sed -i "s/^${moving}\$/${fixed}/" "${file}"
	done
}

# Param: $1 - baseline checkout root
compat_baseline_single_pass() {
	local node="${1%/}/${COMPAT_NODE_TEARDOWN}" swarm="${1%/}/${COMPAT_SWARM_BENCH}"
	_compat_rewrite "${node}" "no single ${COMPAT_NODE_DEPLOY}${COMPAT_NODE_FULL_CYCLE} in ${node}" \
		-v deploy="${COMPAT_NODE_DEPLOY}" -v flag="${COMPAT_NODE_FULL_CYCLE}" '
		at = index($0, deploy flag) {
			$0 = substr($0, 1, at + length(deploy) - 1) substr($0, at + length(deploy flag)); done++
		}
		{ print }
		END { exit done == 1 ? 0 : 1 }
	'
	_compat_rewrite "${swarm}" "no single drill gate after the first deploy in ${swarm}" \
		-v anchor="${COMPAT_SWARM_DRILL}" -v next_round="$(printf '%s\n' "${COMPAT_SWARM_NEXT_ROUND[@]}")" '
		$0 == anchor { print next_round; done++ }
		{ print }
		END { exit done == 1 ? 0 : 1 }
	'
}

# Param: $1 - baseline checkout root
compat_baseline_bridge_mtu() {
	local file="${1%/}/${COMPAT_NETWORKS}"
	if [[ ! -f "${file}" ]] || grep -qF bridge_mtu "${file}"; then
		echo "[compat] baseline-bridge-mtu: ${COMPAT_NETWORKS} is gone or writes the MTU already; drop this fixup" >&2
		return 0
	fi
	_compat_rewrite "${file}" "no single returned block in ${file}" \
		-v mtu="$(printf '%s\n' "${COMPAT_NETWORKS_MTU[@]//\\/\\\\}")" '
		$0 == "        return [" { print "        blocks = ["; open = 1; next }
		{ print }
		open && $0 == "        ]" { print mtu; open = 0; done++ }
		END { exit done == 1 ? 0 : 1 }
	'
}

# Param: $1 - baseline checkout root
compat_baseline_created_bridge_mtu() {
	local file="${1%/}/${COMPAT_CREATE_BRIDGE}"
	[[ -f "${file}" ]] || file="${1%/}/${COMPAT_CREATE}"
	if [[ ! -f "${file}" ]] || grep -qF driver.mtu "${file}"; then
		echo "[compat] baseline-created-bridge-mtu: ${file} is gone or writes the MTU already" >&2
		return 0
	fi
	_compat_rewrite "${file}" "no single bridge create call in ${file}" \
		-v task="${COMPAT_CREATE_TASK}" -v name="${COMPAT_CREATE_NAME}" \
		-v mtu="$(printf '%s\n' "${COMPAT_CREATE_MTU[@]}")" '
		index($0, task) { open = 1 }
		{ line = $0; sub(/get_entity_name/, "entity_name", line) }
		open && line == name { print mtu; open = 0; done++ }
		{ print }
		END { exit done == 1 ? 0 : 1 }
	'
}

# Param: $1 - baseline checkout root
compat_baseline_collections_from_git() {
	local file="${1%/}/${COMPAT_RUNNER_IMAGE}" pins
	if [[ ! -f "${file}" ]] || ! grep -q "${COMPAT_COLLECTIONS_INSTALL}" "${file}"; then
		echo "[compat] baseline-collections-from-git: ${COMPAT_RUNNER_IMAGE} is gone or names no collection itself" >&2
		return 0
	fi
	pins="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)/${COMPAT_COLLECTIONS_PINS}"
	_compat_rewrite "${file}" "a collection of ${file} has no git source in ${pins}" \
		-v install="${COMPAT_COLLECTIONS_INSTALL}" -v dependency="${COMPAT_COLLECTIONS_DEPENDENCY}" '
		FNR == NR && $2 == "name:" { name = $3 }
		FNR == NR && $1 == "source:" { source = $2 }
		FNR == NR && $1 == "version:" { git[name] = "git+" source "," $2 }
		FNR == NR { next }
		$0 ~ install { print; print "      " git[dependency] " \\"; open = 1; next }
		open {
			if ($1 in git) { sub($1, git[$1]) } else { missing++ }
			open = /\\$/
		}
		{ print }
		END { exit missing || !(dependency in git) ? 1 : 0 }
	' "${pins}"
}

# Param: $1 - baseline checkout root
compat_baseline_instagram_bridge() {
	local file="${1%/}/${COMPAT_BRIDGE_VARS}" pin version
	if [[ ! -f "${file}" ]] || ! grep -qF "${COMPAT_BRIDGE_LOOP}" "${file}" || grep -qF "${COMPAT_BRIDGE_VERSION}" "${file}"; then
		echo "[compat] baseline-instagram-bridge: ${COMPAT_BRIDGE_VARS} is gone, has no bridge addon or sets ${COMPAT_BRIDGE_VERSION%:} itself" >&2
		return 0
	fi
	pin="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)/${COMPAT_BRIDGE_PIN}"
	version="$(awk '$1 == "version:" { print $2 }' "${pin}")"
	_compat_rewrite "${file}" "no version in ${pin} or no single ${COMPAT_BRIDGE_LOOP} in ${file}" \
		-v anchor="${COMPAT_BRIDGE_LOOP}" -v key="${COMPAT_BRIDGE_VERSION}" -v version="${version}" '
		$0 == anchor { print key " \"" version "\""; done++ }
		{ print }
		END { exit done == 1 && version != "" ? 0 : 1 }
	'
}

# Param: $1 - baseline checkout root
compat_baseline_matomo_alone() {
	local file="${1%/}/${COMPAT_MATOMO_SERVICES}"
	if [[ ! -f "${file}" || -f "${1%/}/${COMPAT_MATOMO_LOCK}" ]]; then
		echo "[compat] baseline-matomo-alone: ${COMPAT_MATOMO_SERVICES} is gone or its first start takes a lock" >&2
		return 0
	fi
	_compat_rewrite "${file}" "no single ${COMPAT_MATOMO_NAME} in ${file}" -v anchor="${COMPAT_MATOMO_NAME}" '
		{ print }
		$0 == anchor { print "  replicas: 1"; done++ }
		END { exit done == 1 ? 0 : 1 }
	'
}

# Param: $1 - baseline checkout root
compat_baseline_weblate_apart() {
	local file="${1%/}/${COMPAT_TRANSLATE_VARIANTS}"
	if [[ ! -f "${file}" ]]; then
		echo "[compat] baseline-weblate-apart: ${COMPAT_TRANSLATE_VARIANTS} is gone" >&2
		return 0
	fi
	_compat_rewrite "${file}" "cannot read ${file}" '
		/^- / { variant++ }
		/^    [^ ]/ { inside = variant == 1 && $1 == "weblate:" }
		inside && ($1 == "enabled:" || $1 == "shared:") { sub(/true$/, "false") }
		{ print }
	'
}

# Param: $1 name of the fixup array to run, COMPAT_FIXUPS or COMPAT_CHECKOUT_FIXUPS
# Param: $2 root the fixups run against
_compat_run() {
	local -n fixups="$1"
	local fixup
	for fixup in "${fixups[@]}"; do
		echo "[compat] ${fixup}"
		"compat_${fixup//-/_}" "$2"
	done
}

case "${1:-}" in
list)
	printf '%s\n' "${COMPAT_FIXUPS[@]}" "${COMPAT_CHECKOUT_FIXUPS[@]}"
	;;
apply)
	_compat_run COMPAT_FIXUPS "${2:?usage: compat.sh apply <root>}"
	;;
checkout)
	_compat_run COMPAT_CHECKOUT_FIXUPS "${2:?usage: compat.sh checkout <checkout>}"
	;;
*)
	echo "usage: compat.sh list | compat.sh apply <root> | compat.sh checkout <checkout>" >&2
	exit 2
	;;
esac
