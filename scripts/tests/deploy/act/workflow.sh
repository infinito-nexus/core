#!/usr/bin/env bash
set -euo pipefail

: "${ACT_WORKFLOW:?ACT_WORKFLOW is not set (e.g. .github/workflows/call-test-workspace.yml)}"
: "${ACT_EVENT:=workflow_dispatch}"
: "${ACT_JOB:=}"
: "${ACT_MATRIX:=}"
: "${INFINITO_CONTAINER:?INFINITO_CONTAINER is not set; source scripts/meta/env/load.sh or invoke via make}"
: "${ACT_CONTAINER_OPTIONS:=--privileged --label infinito.worktree=${INFINITO_CONTAINER}}"
: "${ACT_NETWORK:=host}"
: "${ACT_PULL:=false}"
: "${ACT_RM:=true}"
: "${ACT_PLATFORM_IMAGE:?ACT_PLATFORM_IMAGE is not set; source scripts/meta/env/load.sh or invoke via make}"
: "${ACT_BIND:=false}"
: "${ACT_INPUTS:=}"
: "${ACT_ENV:=}"
: "${INFINITO_VULNERABILITY_DB_HOST_PATH:?INFINITO_VULNERABILITY_DB_HOST_PATH is not set; run 'make dotenv' to generate the .env single source of truth}"

_act_shared_cache=""
if [[ -n "${INFINITO_CACHE_SHARED_HOST_PATH:-}" ]] &&
	"${PYTHON:?source scripts/meta/env/load.sh or invoke via make}" -m cli.administration.infra docker inspect \
		"$("${PYTHON}" -m cli.administration.infra cache-name frontend)" >/dev/null 2>&1; then
	_act_shared_cache="${INFINITO_CACHE_SHARED_HOST_PATH}"
	ACT_CONTAINER_OPTIONS+=" -v '${_act_shared_cache}:${_act_shared_cache}'"
fi

if [[ "${ACT_PLATFORM_IMAGE}" == local/act-runner-fixed:latest ]] &&
	! docker image inspect "${ACT_PLATFORM_IMAGE}" >/dev/null 2>&1; then
	bash "$(dirname "${BASH_SOURCE[0]}")/build_runner_image.sh"
else
	bash "$(dirname "${BASH_SOURCE[0]}")/pull_runner_image.sh" "${ACT_PLATFORM_IMAGE}"
fi

_act_cache_path="${ACT_ACTION_CACHE_PATH:-/tmp/actcache/act}" # nocheck: act-tool cache path, not a stack variable
_stale_mounts=$(mount | grep -E " on ${_act_cache_path}/[^ ]+ type devtmpfs " || true)
if [[ -n "${_stale_mounts}" ]]; then
	echo "ERROR: stale devtmpfs bind-mounts inside ${_act_cache_path} block act from refreshing the actions cache." >&2
	echo "Affected mountpoints:" >&2
	echo "${_stale_mounts}" | awk '{print "  " $3}' >&2
	echo "Fix (run on the host, outside the agent sandbox):" >&2
	echo "  mount | awk -v p='${_act_cache_path}/' '\$5==\"devtmpfs\" && index(\$3,p)==1 {print \$3}' | sudo xargs -r umount" >&2
	echo "  sudo rm -rf ${_act_cache_path}" >&2
	exit 3
fi

echo "=== act: workflow=${ACT_WORKFLOW} event=${ACT_EVENT} job=${ACT_JOB:-<all>} matrix=${ACT_MATRIX:-<none>} inputs=${ACT_INPUTS:-<none>} ==="

# TODO: drop this sanitize step once act's schema knows `queue` --
# upstream: https://github.com/nektos/act/pull/6152
_act_queue_re='^[[:space:]]*queue:[[:space:]]*(single|max)[[:space:]]*$'
_act_sanitized="$(mktemp -d)"
trap 'rm -rf "${_act_sanitized}"' EXIT
_act_workflow="${_act_sanitized}/$(basename "${ACT_WORKFLOW}")"
if [[ -d "${ACT_WORKFLOW}" ]]; then
	cp -r "${ACT_WORKFLOW}" "${_act_workflow}"
	find "${_act_workflow}" -type f -name '*.y*ml' \
		-exec sed -i -E "/${_act_queue_re}/d" {} +
else
	grep -vE "${_act_queue_re}" "${ACT_WORKFLOW}" >"${_act_workflow}"
fi
# Exception: --concurrent-jobs only limits jobs. act starts up to four matrix rows
# of one job at once, and on this host they would share one Docker daemon.
find "${_act_sanitized}" -type f -name '*.y*ml' \
	-exec sed -i -E 's/^([[:space:]]*)strategy:[[:space:]]*$/&\n\1  max-parallel: 1/' {} +
_act_pip_cache_re="^([[:space:]]*cache:[[:space:]]*)[\"']?pip[\"']?[[:space:]]*$"
if [[ -n "${_act_shared_cache}" ]]; then
	find "${_act_sanitized}" -type f -name '*.y*ml' \
		-exec sed -i -E "s/${_act_pip_cache_re}/\\1\"\"/" {} +
fi

cmd=(act "${ACT_EVENT}" -W "${_act_workflow}")
cmd+=(-P "ubuntu-latest=${ACT_PLATFORM_IMAGE}")
cmd+=(-P "ubuntu-24.04-arm=${ACT_PLATFORM_IMAGE}")
_act_repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
_act_workflows_dir="${_act_repo_root}/.github/workflows"
while read -r _act_label; do
	cmd+=(-P "${_act_label}=${ACT_PLATFORM_IMAGE}")
done < <(grep -rhE 'runs-on:' "${_act_workflows_dir}" | grep -oE 'ubuntu-[0-9]+\.[0-9]+' | sort -u)

if [[ -n "${ACT_JOB}" ]]; then
	cmd+=(-j "${ACT_JOB}")
fi
if [[ -n "${ACT_MATRIX}" ]]; then
	IFS=';' read -ra _act_matrix_filters <<<"${ACT_MATRIX}"
	for pair in "${_act_matrix_filters[@]}"; do
		cmd+=(--matrix "${pair}")
	done
fi
if [[ -n "${ACT_INPUTS}" ]]; then
	for pair in ${ACT_INPUTS}; do
		cmd+=(--input "${pair}")
	done
fi
if [[ -n "${ACT_ENV}" ]]; then
	IFS=';' read -ra _act_env_pairs <<<"${ACT_ENV}"
	for pair in "${_act_env_pairs[@]}"; do
		pair="${pair#"${pair%%[![:space:]]*}"}"
		pair="${pair%"${pair##*[![:space:]]}"}"
		if [[ -n "${pair}" ]]; then
			cmd+=(--env "${pair}")
		fi
	done
fi
if [[ -n "${_act_shared_cache}" ]]; then
	cmd+=(--env "PIP_CACHE_DIR=${_act_shared_cache}/pip")
fi
mkdir -p "${INFINITO_VULNERABILITY_DB_HOST_PATH}"
cmd+=(--container-options "${ACT_CONTAINER_OPTIONS} --volume ${INFINITO_VULNERABILITY_DB_HOST_PATH}:${INFINITO_VULNERABILITY_DB_HOST_PATH}")
cmd+=(--env "INFINITO_VULNERABILITY_DB_HOST_PATH=${INFINITO_VULNERABILITY_DB_HOST_PATH}")
if [[ -n "${ACT_NETWORK}" ]]; then
	cmd+=(--network "${ACT_NETWORK}")
fi
cmd+=(--concurrent-jobs "1")

cmd+=(--pull="${ACT_PULL}")
cmd+=(--action-offline-mode)
cmd+=(--action-cache-path "${ACT_ACTION_CACHE_PATH:-/tmp/actcache/act}") # nocheck: act-tool cache path, not a stack variable
if [[ "${ACT_RM}" == "true" ]]; then
	cmd+=(--rm)
fi
cmd+=(--cache-server-addr 127.0.0.1)
cmd+=(--artifact-server-addr 127.0.0.1)
if [[ "${ACT_BIND}" != "true" ]] && compgen -G "${_act_repo_root}/roles/web-app-cst-*" >/dev/null; then
	echo "act: binding the checkout to carry the pulled custom roles (roles/web-app-cst-*)"
	ACT_BIND=true
fi
if [[ "${ACT_BIND}" == "true" ]]; then
	cmd+=(--bind)
	cmd+=(--env "INFINITO_DOTENV_HOST_OWNED=true")
fi

"${cmd[@]}"
