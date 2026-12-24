#!/usr/bin/env bash
# nocheck: raw-docker
# svc-runner checks: container health, DooD socket, and (first pass only) a
# variant-0 nested web-app-dashboard deploy in a sealed throwaway dockerd.
# No GitHub/GHCR.
set -euo pipefail

export CONTAINER_EXEC_TIMEOUT=3h

fail_count=0

echo "DinD mode: verifying runner containers started..."
for i in $(seq 1 "${RUNNER_COUNT}"); do
    state=$(container inspect --type container --format '{{.State.Status}}' "${RUNNER_PROJECT_PREFIX}-${i}" 2>/dev/null || echo "not found")
    if [[ "${state}" != "running" ]]; then
        echo "FAIL: ${RUNNER_PROJECT_PREFIX}-${i} is not running (state=${state})"
        fail_count=$((fail_count + 1))
    else
        echo "OK: ${RUNNER_PROJECT_PREFIX}-${i} is running"
    fi
done
[[ "${fail_count}" -eq 0 ]] || { echo "FAIL: ${fail_count} container(s) not healthy in DinD"; exit 1; }

echo "DinD mode: verifying DooD socket in ${RUNNER_PROJECT_PREFIX}-1..."
if ! docker exec "${RUNNER_PROJECT_PREFIX}-1" docker version >/dev/null 2>&1; then
    echo "FAIL: Docker socket not accessible inside ${RUNNER_PROJECT_PREFIX}-1 — DooD broken in DinD"
    exit 1
fi
echo "OK: DooD socket accessible inside ${RUNNER_PROJECT_PREFIX}-1"

if [[ "${RUNNER_FLAVOR:-}" == "local" ]]; then
    IFS=: read -r -a _roots <<<"${RUNNER_WORKTREE_ROOTS:?}"
    for i in $(seq 1 "${RUNNER_COUNT}"); do
        for root in "${_roots[@]}"; do
            if ! container exec "${RUNNER_PROJECT_PREFIX}-${i}" test -d "${root}"; then
                echo "FAIL: worktree root ${root} is not mounted in ${RUNNER_PROJECT_PREFIX}-${i}"
                exit 1
            fi
        done
    done
    echo "OK: every worktree root is mounted at its host path in every runner"
fi

if [[ "${DEPLOY_IS_UPDATE:-false}" == "true" ]]; then
    echo "Skipping full deploy on the update pass (validated on the first pass)"
    echo "ALL LOCAL CHECKS PASSED (DinD)"
    exit 0
fi

if [[ "${RUNNER_NESTED_DEPLOY:?}" != "true" ]]; then
    echo "Skipping full deploy on this node (the stack host runs it once per cluster)"
    echo "ALL LOCAL CHECKS PASSED (DinD)"
    exit 0
fi

archive_changing_folder() {
    local changed_while_read=1
    tar -C "$1" --numeric-owner -cf - . || [[ $? -eq ${changed_while_read} ]]
}

_iso_src="${RUNNER_INSTALL_DIR}/1/nested-src"
_iso_env="${_iso_src}/custom.env"
_iso_pin="{ cat ${_iso_env} 2>/dev/null; printf '\n%s\n' INFINITO_CACHE_STACK=false; } > ${_iso_env}.pin && mv -f ${_iso_env}.pin ${_iso_env} && chmod 0600 ${_iso_env}"
echo "DinD mode: running full reinstall deploy inside ${RUNNER_PROJECT_PREFIX}-1..."
if [[ "${RUNNER_FLAVOR:-}" == "local" ]]; then
    if ! container exec "${RUNNER_PROJECT_PREFIX}-1" test -d "${RUNNER_SRC_DIR}"; then
        echo "FAIL: ${RUNNER_SRC_DIR} lies outside the worktree roots ${RUNNER_WORKTREE_ROOTS} of ${RUNNER_PROJECT_PREFIX}-1"
        exit 1
    fi
else
    container exec --user root "${RUNNER_PROJECT_PREFIX}-1" mkdir -p "${RUNNER_SRC_DIR}"
    archive_changing_folder "${RUNNER_SRC_DIR}" \
        | container exec -i --user root "${RUNNER_PROJECT_PREFIX}-1" tar -C "${RUNNER_SRC_DIR}" -xpf -
fi
container exec --user root "${RUNNER_PROJECT_PREFIX}-1" \
    bash -c "rm -rf ${_iso_src} && mkdir -p ${_iso_src} && tar -C ${RUNNER_SRC_DIR} --exclude='./.env' --exclude='./compose/coredns/Corefile' --exclude='./.venvs' --exclude='./venv' --exclude='./build' --exclude='*/node_modules' --exclude='*/__pycache__' -cf - . | tar -C ${_iso_src} -xf - && ${_iso_pin} && chown -R ${RUNNER_USER}:${RUNNER_USER} ${_iso_src}"
container exec "${RUNNER_PROJECT_PREFIX}-1" bash -c "cd ${_iso_src} && make install"

_deploy_rc=0
# shellcheck disable=SC2016
container exec "${RUNNER_PROJECT_PREFIX}-1" bash -c '
    set -euo pipefail
    cd "'"${_iso_src}"'"
    INFINITO_DISTRO=debian make build-dependency
    INFINITO_DISTRO=debian make build
    img="$(INFINITO_DISTRO=debian bash scripts/meta/resolve/image/local.sh)"

    INFINITO_DISTRO=debian INFINITO_DISTROS=debian \
    INFINITO_INVENTORY_DIR=/tmp/runner-dind-inventory \
    INFINITO_IMAGE="$img" INFINITO_BUILD=0 INFINITO_PULL_POLICY=never \
    make compose-deploy mode=reinstall type=server \
        apps=web-app-dashboard variant=0 \
        disable=matomo,sso,asset,simpleicons,logout,css,prometheus,docs
' || _deploy_rc=$?
if [[ "${_deploy_rc}" -ne 0 ]]; then
    echo "FAIL: local full reinstall deploy failed (rc=${_deploy_rc}; 124 means CONTAINER_EXEC_TIMEOUT=${CONTAINER_EXEC_TIMEOUT} ran out, 137 a SIGKILL from that timeout or the OOM killer)"
    exit 1
fi
echo "OK: local full reinstall deploy succeeded (dev stack, no GitHub)"

echo "ALL LOCAL CHECKS PASSED (DinD)"
