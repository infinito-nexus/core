#!/usr/bin/env bash
set -euo pipefail

# Single entry point for every local deploy flow.
#
# Routing environment variables (set them via `make compose-deploy<short>=<value>`;
# `make compose-deploy` maps the short Make variables to the INFINITO_* env vars):
#   mode        initialize (default) | reinstall | update
#                               Short Make alias: mode.
#   bundles            optional. Comma-separated bundle names. When
#                               set, routes to bundles/fresh.sh (initialize
#                               or reinstall) or bundles/update.sh (update).
#                               apps then names the part of the
#                               bundles to deploy; unset deploys all
#                               of them, an app outside them exits 2.
#   apps               optional. Comma-separated app ids. When set
#                               (and bundles is not), routes to the
#                               selection.sh of the chosen verb.
#                               Short Make alias: apps
#   purge     true | false (default: false). When true and
#                               apps is set (and bundles is not), runs
#                               the entity purge before the deploy.
#                               Short Make alias: purge

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../../../../.." && pwd)"
cd "${REPO_ROOT}"

mkdir -p build
echo $$ >build/deploy.pid

MODE="${mode:-initialize}" # nocheck: deploy router knob; routes to apps/<verb>/ subscripts
PURGE="${purge:-false}"    # nocheck: deploy router knob; gates entity pre-purge

printf '=== compose-deploy: mode=%s apps=%s bundles=%s variant=%s full_cycle=%s purge=%s disable=%s playwright_keep=%s\n' \
	"${MODE}" "${apps:-}" "${bundles:-}" "${variant:-}" "${full_cycle:-false}" \
	"${PURGE}" "${disable:-}" "${INFINITO_PLAYWRIGHT_KEEP:-}"

case "${MODE}" in
initialize | reinstall | update) ;;
*)
	echo "ERROR: invalid mode='${MODE}' (must be initialize|reinstall|update)" >&2
	exit 2
	;;
esac

TORN_DOWN_MARKER="${REPO_ROOT}/.stack-torn-down"
if [[ "${MODE}" == "update" ]] && [[ "${PURGE}" != "true" ]] &&
	[[ -f "${TORN_DOWN_MARKER}" ]]; then
	cat >&2 <<-EOF
		ERROR: refusing mode=update against a torn-down stack.

		$(cat "${TORN_DOWN_MARKER}")

		An update deploys onto whatever is running. With the subjects down it
		fails on a symptom of the teardown - a missing redis, an empty database
		- and not on whatever broke the run that left them down. Fixing that
		symptom fixes nothing.

		Re-run with purge=true to clear the entity state first, or with
		mode=reinstall for a fresh baseline. Both remove ${TORN_DOWN_MARKER}.
	EOF
	exit 1
fi
if [[ -n "${bundles:-}" ]]; then
	"${PYTHON:-python3}" -m utils.inventory.bundle_apps "${bundles}" --only "${apps:-}" >/dev/null
fi
rm -f "${TORN_DOWN_MARKER}"

run_pre_purge() {
	if [[ "${PURGE}" == "true" ]]; then
		echo ">>> Pre-purging entities for apps=${apps}"
		bash scripts/tests/deploy/local/purge/entity.sh
	fi
}

if [[ -n "${bundles:-}" ]]; then
	case "${MODE}" in
	initialize | reinstall)
		target="${SCRIPT_DIR}/bundles/fresh.sh"
		;;
	update)
		target="${SCRIPT_DIR}/bundles/update.sh"
		;;
	esac
elif [[ -n "${apps:-}" ]]; then
	case "${MODE}" in
	initialize)
		run_pre_purge
		exec bash "${SCRIPT_DIR}/apps/initialize/selection.sh" "${apps}"
		;;
	reinstall)
		run_pre_purge
		target="${SCRIPT_DIR}/apps/reinstall/selection.sh"
		;;
	update)
		run_pre_purge
		target="${SCRIPT_DIR}/apps/update/selection.sh"
		;;
	esac
else
	case "${MODE}" in
	initialize)
		echo "=== local full deploy (distro=${INFINITO_DISTRO}) ==="
		target="${SCRIPT_DIR}/apps/initialize/all.sh"
		;;
	reinstall)
		echo "ERROR: mode=reinstall requires apps= or bundles=" >&2
		exit 2
		;;
	update)
		target="${SCRIPT_DIR}/apps/update/all.sh"
		;;
	esac
fi

exec bash "${target}"
