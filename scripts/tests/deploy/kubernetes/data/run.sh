#!/usr/bin/env bash
# Param:
#   engine                       central engine of a k3s cluster, see utils.tests.kubernetes.data
#   part                         servers | instances | restore
#   KUBERNETES_DATA_RESULTS      folder for the rounds, their records and the logs of a failed run
#   SWARM_NAME                   optional cluster id (default k3s-<engine>-<part>)
#   INFINITO_KEEP_SWARM_NODES    true keeps the lab for inspection
#   disable                      optional services kept out of the lab, because they do not run on Kubernetes yet
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
	exec sudo --preserve-env="$(compgen -e | paste -sd, -)" env "PATH=$PATH" "HOME=$HOME" bash "$0" "$@"
fi

: "${engine:?engine is required}"
: "${part:?part=<servers|instances|restore> is required}"
: "${KUBERNETES_DATA_RESULTS:?KUBERNETES_DATA_RESULTS is required}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../../../../.." && pwd)"
cd "${REPO_ROOT}"

export APP_ID="svc-db-${engine}"
export SWARM_NAME="${SWARM_NAME:-k3s-${engine}-${part}}"
export INFINITO_DEPLOY_MODE=kubernetes
export variant=0
export disable="${disable:-container_backup,docs,semaphore,tor}"
RUNNER_TEMP="${RUNNER_TEMP:-$(mktemp -d)}"
export RUNNER_TEMP

set -a
# shellcheck source=scripts/tests/deploy/swarm/utils/topology/base.sh
. "${REPO_ROOT}/scripts/tests/deploy/swarm/utils/topology/base.sh"
set +a

# shellcheck source=scripts/meta/env/load.sh
source scripts/meta/env/load.sh

teardown() {
	local rc=$?
	if [ "${rc}" -ne 0 ]; then
		INFINITO_RESCUE_DIAGNOSTICS_DIR="${KUBERNETES_DATA_RESULTS}" \
			bash "${REPO_ROOT}/scripts/tests/deploy/swarm/utils/collect/kubernetes.sh" || true # nocheck: shell-or-true -- best-effort diagnostics in the EXIT trap
	fi
	bash "${REPO_ROOT}/scripts/tests/deploy/swarm/utils/clean/teardown.sh" || true # nocheck: shell-or-true -- best-effort teardown in the EXIT trap
	chmod -R a+rX "${KUBERNETES_DATA_RESULTS}" ||
		echo "the upload cannot read all of ${KUBERNETES_DATA_RESULTS}" >&2
	return "${rc}"
}
trap teardown EXIT

INFINITO_IMAGE="$(bash scripts/meta/resolve/image/local.sh)"
docker image inspect "${INFINITO_IMAGE}" >/dev/null 2>&1 ||
	INFINITO_IMAGE="$(bash scripts/meta/resolve/image/ci.sh)"
export INFINITO_IMAGE

mkdir -p "${KUBERNETES_DATA_RESULTS}"
bash scripts/tests/deploy/swarm/routine/01_bootstrap.sh
python3 -m utils.tests.kubernetes.data --part "${part}" --results "${KUBERNETES_DATA_RESULTS}"
