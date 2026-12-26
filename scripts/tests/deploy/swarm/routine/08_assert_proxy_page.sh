#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# shellcheck disable=SC1091
source "${SCRIPT_DIR}/../utils/_context.sh"

if [ "${APP_ID}" != "web-app-mediawiki" ]; then
	echo "SKIP: proxy page check: ${APP_ID} serves no wiki page"
	exit 0
fi

ROUND="$(PYTHONPATH="${_REPO_ROOT}" "${PYTHON}" -c "
from cli.administration.deploy.development.inventory import filter_plan_to_variants, plan_dev_inventory_matrix
from cli.administration.deploy.development.variant_select import env_variant
from utils.tests.swarm.derive_includes import applications_for_round, derive_includes

plan = plan_dev_inventory_matrix(roles_dir='${_REPO_ROOT}/roles', primary_apps=['${APP_ID}'], base_inventory_dir='${_REPO_ROOT}')
variant, _, variants, _, _ = filter_plan_to_variants(plan, env_variant() or None)[-1]
enabled = applications_for_round(variants)['${APP_ID}']['services']['matomo']['enabled']
deployed = 'web-app-matomo' in derive_includes('${APP_ID}', variants=variants)
print(variant, {True: deployed, False: False}[enabled])
")"
if [ "${ROUND#* }" = "False" ]; then
	echo "SKIP: proxy page check: variant ${ROUND% *} of ${APP_ID} runs without Matomo"
	exit 0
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
READER="$(
	wiki eval <<'PHP'
$reader = MediaWiki\User\User::createNew("Swarm drill") ?? MediaWiki\User\User::newFromName("Swarm drill");
$prefix = $GLOBALS["wgCookiePrefix"];
echo "Server: {$GLOBALS["wgCanonicalServer"]}\nCookie: {$prefix}UserID={$reader->getId()}; {$prefix}Token={$reader->getToken()}\n";
PHP
)"
SERVER="$(sed -n 's/^Server: //p' <<<"${READER}")"
PAGE_URL="${SERVER:?the wiki named no server address}/index.php/Swarm_drill"

matomo_site_in_head() {
	"${PYTHON}" -c '
import re, sys

attributes = r"""(?=[\s/>])((?:[^>"\x27]|"[^"]*"|\x27[^\x27]*\x27)*)"""
head_element = re.compile(
    rf"\s*(?:<!--.*?-->|<(?:base|link|meta){attributes}>"
    rf"|<(title|style|script|noscript|template){attributes}>(.*?)</\2\s*>)",
    re.I | re.S,
)
page = sys.stdin.read()
found = re.match(rf"\s*<!DOCTYPE html>\s*<html{attributes}>\s*<head{attributes}>", page, re.I)
while found:
    found = head_element.match(page, found.end())
    site = found and re.fullmatch(r"\s+data-matomo-site-id=\"([1-9][0-9]*)\"", found[3] or "")
    if site and "matomo.js" in found[4]:
        print(site[1])
        sys.exit(0)
sys.exit(1)
'
}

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
	if ! SITE_ID="$(matomo_site_in_head <<<"${PAGE}")"; then
		echo "FAILURE: ${PAGE_URL} holds no Matomo script with a site id inside its head element"
		exit 1
	fi
done

echo "==> proxy page check passed: ${replicas#*/} answers of ${PAGE_URL} hold the Matomo script of site ${SITE_ID} inside the head element after ${ENTITY} left ${INITIAL_NODE}"
