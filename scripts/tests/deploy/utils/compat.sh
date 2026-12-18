#!/usr/bin/env bash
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
)

COMPAT_DOWN_DIR="cli/administration/deploy/development"
COMPAT_DOWN_VOLUMES='"down", "--remove-orphans", "-v"'

COMPAT_NODE_TEARDOWN="scripts/tests/deploy/ci/dedicated.sh"
# shellcheck disable=SC2016  # the baseline's teardown line, matched literally
COMPAT_NODE_DOWN='"${PYTHON}" -m cli.administration.deploy.development down'
# shellcheck disable=SC2016  # lines the baseline's cleanup trap expands, not this script
COMPAT_NODE_COMMIT=(
	'	echo ">>> [compat] baseline-node-kept: committing the rootfs of ${INFINITO_CONTAINER} onto ${INFINITO_IMAGE} for migration pass 2"'
	'	((rc != 0)) || docker commit "${INFINITO_CONTAINER}" "${INFINITO_IMAGE}" >/dev/null || rc=$?'
)

COMPAT_TEST_GATES=(
	"tasks/stages/02_server.yml:test-e2e-playwright"
	"tasks/stages/03_destructor.yml:test-e2e-cli"
)

# Param: $1 filesystem root
# pacman 7 runs XferCommand as DownloadUser; a baseline before v17.0.0 points
# XferCommand at its curl downloader, which as alpm cannot write the sync db.
compat_arch_pacman_download_user() {
	local conf="${1%/}/etc/pacman.conf"
	[[ -f "${conf}" ]] || return 0
	grep -qxF DisableSandbox "${conf}" || return 0
	sed -i 's/^DownloadUser[[:space:]]*=/#DownloadUser =/' "${conf}"
}

# Param: $1 stage file
# Param: $2 test role whose include, with its when: on the next line, turns off
_compat_gate_off() {
	local file="$1" role="$2" patched
	patched="$(mktemp)"
	if ! awk -v role="${role}" '
		armed && /^[[:space:]]*when: / { sub(/when: .*/, "when: false"); done++ }
		{ armed = 0 }
		$0 ~ "^[[:space:]]*name: \"?" role "\"?$" { armed = 1 }
		{ print }
		END { exit done == 1 ? 0 : 1 }
	' "${file}" >"${patched}"; then
		rm -f "${patched}"
		echo "[compat] no when: gate under the ${role} include in ${file}" >&2
		return 1
	fi
	cat "${patched}" >"${file}"
	rm -f "${patched}"
}

# Param: $1 meta/services.yml of the test role, absent for a role without one
# Param: $2 test role whose required_by block is dropped
_compat_required_by_off() {
	local file="$1" role="$2" patched
	[[ -f "${file}" ]] || return 0
	patched="$(mktemp)"
	if ! awk -v role="${role}" '
		match($0, /^[^[:space:]#][^:]*:/) { owner = substr($0, 1, RLENGTH - 1) }
		dropping && (/^[[:space:]]*$/ || match($0, /^[[:space:]]*/) && RLENGTH > depth) { next }
		{ dropping = 0 }
		owner == role && match($0, /^[[:space:]]+required_by:/) { depth = RLENGTH - length("required_by:"); dropping = 1; next }
		{ print }
	' "${file}" >"${patched}"; then
		rm -f "${patched}"
		echo "[compat] cannot drop the required_by of ${role} in ${file}" >&2
		return 1
	fi
	cat "${patched}" >"${file}"
	rm -f "${patched}"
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
	local file="${1%/}/${COMPAT_NODE_TEARDOWN}" patched
	patched="$(mktemp)"
	if ! awk -v anchor="${COMPAT_NODE_DOWN}" -v commit="$(printf '%s\n' "${COMPAT_NODE_COMMIT[@]}")" '
		index($0, anchor) { print commit; done++ }
		{ print }
		END { exit done == 1 ? 0 : 1 }
	' "${file}" >"${patched}"; then
		rm -f "${patched}"
		echo "[compat] no single ${COMPAT_NODE_DOWN} teardown in ${file}" >&2
		return 1
	fi
	cat "${patched}" >"${file}"
	rm -f "${patched}"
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
