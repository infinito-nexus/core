#!/usr/bin/env bash
# Loads the Wazuh content of all roles into one indexer and lets it read what
# the applications of a CI run logged. messages.sh then sends its findings.
#
# Param:
#   WAZUH_LINES_DIR   the recorded lines, one folder per deploy
#   WAZUH_LEDGER      what earlier runs proved, may be missing
#   WAZUH_OUT_DIR     gets ledger.json and proven-tiers.md
#   WAZUH_PLANNED     the applications whose turn it was, may be empty
#   WAZUH_TEST_PORT   the local port of the indexer; messages.sh takes the next two
set -euo pipefail

: "${WAZUH_LINES_DIR:?}" "${WAZUH_LEDGER:?}" "${WAZUH_OUT_DIR:?}" "${WAZUH_TEST_PORT:?}"

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "${here}/../../.."

image="$(bash scripts/meta/resolve/image/service_ref.sh web-app-wazuh indexer mirror)"
bash scripts/github/runner/pull_with_retry.sh "${image}"
container="$(docker run --detach --user wazuh-indexer \
	--publish "127.0.0.1:${WAZUH_TEST_PORT}:9200" \
	--volume "${here}/indexer:/test:ro" \
	--volume "${PWD}/tests/utils/wazuh/opensearch.yml:/opensearch.yml:ro" \
	--entrypoint /test/start.sh "${image}" /opensearch.yml)"

cleanup() {
	local status=$?
	if [[ "${status}" -ne 0 ]]; then
		docker logs --tail 100 "${container}" >&2
	fi
	docker rm --force --volumes "${container}" >/dev/null
	exit "${status}"
}
trap cleanup EXIT

mkdir -p "${WAZUH_LINES_DIR}"
python3 -m utils.tests.wazuh.rules \
	--url "http://127.0.0.1:${WAZUH_TEST_PORT}" \
	--lines "${WAZUH_LINES_DIR}" \
	--ledger "${WAZUH_LEDGER}" \
	--planned "${WAZUH_PLANNED:-}" \
	--out "${WAZUH_OUT_DIR}"
bash scripts/tests/wazuh/messages.sh "${container}"
