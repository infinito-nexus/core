#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# shellcheck disable=SC1091
source "${SCRIPT_DIR}/../utils/_context.sh"

if [ "${APP_ID}" != "web-app-mediawiki" ]; then
	echo "SKIP: proxy page check: ${APP_ID} serves no wiki page"
	exit 0
fi

ROUND="$(FILE_TOKENS=/dev/null PYTHONPATH="${_REPO_ROOT}" "${PYTHON}" -m utils.tests.swarm.proxy_page round)"
if [ "${ROUND#* }" = "False" ]; then
	echo "SKIP: proxy page check: variant ${ROUND% *} of ${APP_ID} runs without Matomo"
	exit 0
fi

if [ ! -v INITIAL_NODE ]; then
	services="$(docker exec "${MGR}" docker service ls --format '{{.Name}}')"
	if ! grep -qxF "${SERVICE_NAME}" <<<"${services}"; then
		echo "SKIP: proxy page check: this job ended with the stack of ${APP_ID} torn down"
		exit 0
	fi
fi

: "${INITIAL_NODE:?INITIAL_NODE is required (written by 05_seed_content.sh)}"
: "${NEW_NODE:?NEW_NODE is required (written by 06_drain_worker.sh)}"

moved=false
for i in $(seq 1 "${RESCHED_TIMEOUT}"); do
	left=$(docker exec "${MGR}" docker service ps --filter "node=${INITIAL_NODE}" \
		--format '{{.CurrentState}}' "${SERVICE_NAME}")
	replicas=$(service_replicas "${MGR}" "${SERVICE_NAME}")
	running=$(grep -c '^Running' <<<"${left}" || [ "$?" -eq 1 ])
	echo "[${i}] ${ENTITY} replicas: ${replicas}, still running on ${INITIAL_NODE}: ${running}"
	if [ "${running}" -eq 0 ] && grep -qE '^([1-9][0-9]*)/\1$' <<<"${replicas}"; then
		moved=true
		break
	fi
	sleep 1
done
if [ "${moved}" != "true" ]; then
	echo "FAILURE: ${ENTITY} did not leave ${INITIAL_NODE} within ${RESCHED_TIMEOUT}s"
	exit 1
fi

APP_CTR=$(service_container_id "${NEW_NODE}" "${SERVICE_NAME}")
if [ -z "${APP_CTR}" ]; then
	echo "FAILURE: cannot locate ${ENTITY} container on ${NEW_NODE}"
	exit 1
fi

wiki() {
	docker exec -i "${NEW_NODE}" docker exec -i -u www-data "${APP_CTR}" php maintenance/run.php "$@"
}

PAGE_TOKEN="$(cat /proc/sys/kernel/random/uuid)"
wiki edit Swarm_drill <<<"${PAGE_TOKEN}"
READER="$(tail -n +2 "${_REPO_ROOT}/roles/${APP_ID}/files/php/swarm_drill_reader.php" | wiki eval)"
SERVER="$(sed -n 's/^Server: //p' <<<"${READER}")"
PAGE_URL="${SERVER:?the wiki named no server address}/index.php/Swarm_drill"

for i in $(seq 1 "${replicas#*/}"); do
	if ! PAGE="$(sed -n '/^Cookie: /p' <<<"${READER}" |
		docker exec -i "${MGR}" curl -fksS --compressed --max-time 60 --connect-to "::${MGR_IP}:" -H @- "${PAGE_URL}")"; then
		echo "FAILURE: the proxy did not serve ${PAGE_URL} (request ${i} of ${replicas#*/})"
		exit 1
	fi
	if ! grep -qF "${PAGE_TOKEN}" <<<"${PAGE}"; then
		echo "FAILURE: the proxy answered ${PAGE_URL} without the text the drill wrote into the page"
		exit 1
	fi
	if ! SITE_ID="$(PYTHONPATH="${_REPO_ROOT}" "${PYTHON}" -m utils.tests.swarm.proxy_page site <<<"${PAGE}")"; then
		echo "FAILURE: ${PAGE_URL} holds no Matomo script with a site id inside its head element, or still a content security policy in a meta element"
		exit 1
	fi
done

echo "==> proxy page check passed: ${replicas#*/} answers of ${PAGE_URL} hold the Matomo script of site ${SITE_ID} inside the head element after ${ENTITY} left ${INITIAL_NODE}"
