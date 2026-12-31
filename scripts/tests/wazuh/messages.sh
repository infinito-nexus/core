#!/usr/bin/env bash
# Proves that a finding reaches a person: puts an Alertmanager beside a running
# indexer and stand-ins for the Telegram API and the mail server on this host.
#
# Param:
#   $1                the container of the indexer
#   WAZUH_TEST_PORT   the local port of the indexer; the stand-ins take the next two
set -euo pipefail

indexer="${1:?Usage: messages.sh <container of the indexer>}"
: "${WAZUH_TEST_PORT:?}"
telegram=$((WAZUH_TEST_PORT + 1))
mail=$((WAZUH_TEST_PORT + 2))

cd "$(dirname "${BASH_SOURCE[0]}")/../../.."

made="$(mktemp -d)"
network=""
joined=""
alertmanager=""

cleanup() {
	local status=$?
	if [[ -n "${alertmanager}" ]]; then
		if [[ "${status}" -ne 0 ]]; then
			docker logs --tail 100 "${alertmanager}" >&2
		fi
		docker rm --force --volumes "${alertmanager}" >/dev/null
	fi
	if [[ -n "${network}" ]]; then
		if [[ -n "${joined}" ]]; then
			docker network disconnect --force "${network}" "${indexer}"
		fi
		docker network rm "${network}" >/dev/null
	fi
	rm -rf "${made}"
	exit "${status}"
}
trap cleanup EXIT

network="$(docker network create "wazuh-messages-$$")"
docker network connect "${network}" "${indexer}"
joined=1
host="$(docker network inspect --format '{{(index .IPAM.Config 0).Gateway}}' "${network}")"

python3 -m utils.tests.wazuh.messages config \
	--host "${host}" --telegram "${telegram}" --mail "${mail}" \
	--out "${made}/alertmanager.yml"

image="$(bash scripts/meta/resolve/image/service_ref.sh web-app-prometheus alertmanager mirror)"
bash scripts/github/runner/pull_with_retry.sh "${image}"
alertmanager="$(docker run --detach --network "${network}" \
	--volume "${made}/alertmanager.yml:/etc/alertmanager/alertmanager.yml:ro" \
	"${image}")"
address="$(docker inspect --format '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "${alertmanager}")"

python3 -m utils.tests.wazuh.messages prove \
	--host "${host}" --telegram "${telegram}" --mail "${mail}" \
	--url "http://127.0.0.1:${WAZUH_TEST_PORT}" \
	--alertmanager "${address}:9093" --other "${host}:${telegram}"
