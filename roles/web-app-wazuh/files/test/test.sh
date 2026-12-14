#!/usr/bin/env bash
# shellcheck shell=bash
#
# web-app-wazuh role test, dev and CI only (criteria B, I, J):
#   B  the same message text from the self-test tag and an app tag stays two alerts, one per tag
#   J  only an opted-in tag is forwarded, also after its container is recreated; an excluded
#      tag and the Wazuh containers' own logs never are
#   I  synthetic credentials sent through the app's request paths appear nowhere in Wazuh
#   G  the deployed code check and FIM report a throwaway checkout's findings (deployed_code.py)
# Without an opted-in app, B, I and J's opted-in half skip; the self-test canary, J's
# exclusions and G still run, in compose and in swarm.
#
# Env (all required; the role's test.env carries them):
#   ALERTS_INDEX              the indexer's alert index pattern
#   APP_ENTITY, APP_DECODER   an opted-in app's journald tag and parent decoder; set only with one
#   APP_URL, APP_HOST         that app's local HTTP port and its Host header
#   APP_SERVICE               that app's swarm service; empty in compose mode
#   CANARY_MARKER, CANARY_RULE  the canary text and the self-test canary rule
#   DEPLOYED_CODE_PROOF, DEPLOYED_CODE_SCRIPT, DEPLOYED_CODE_TAG  see deployed_code.py
#   FOREIGN_ENTITY            a role's entity that is not opted in
#   OPTED_ENTITIES            every opted-in entity, comma separated; empty skips the app checks
#   INDEXER_URL, INDEXER_USER, INDEXER_PASSWORD  the indexer API
#   MANAGER_LOGS_VOLUME       the Docker volume holding the manager's logs
#   REMOTE_APP_SKIP           why an app on another node is skipped
#   RESOLVE_CONTAINER_ID      the resolve-container-id helper; empty in compose mode
#   SELFTEST_TAG, SELFTEST_DECODER  the reserved self-test tag and its decoder
#   RETRIES, SLEEP_SECONDS    polling for an alert
#   TEST_IMAGE                image of the throwaway log containers
#   WAZUH_CONTAINERS          the Wazuh containers' names, or their service keys with WAZUH_STACK, comma separated
#   WAZUH_STACK               the Wazuh swarm stack; empty in compose mode

set -euo pipefail

: "${ALERTS_INDEX:?}" "${CANARY_MARKER:?}" "${CANARY_RULE:?}" "${FOREIGN_ENTITY:?}"
: "${INDEXER_URL:?}" "${INDEXER_USER:?}" "${INDEXER_PASSWORD:?}" "${MANAGER_LOGS_VOLUME:?}"
: "${SELFTEST_TAG:?}" "${SELFTEST_DECODER:?}" "${RETRIES:?}" "${SLEEP_SECONDS:?}"
: "${TEST_IMAGE:?}" "${WAZUH_CONTAINERS:?}" "${REMOTE_APP_SKIP:?}"
: "${OPTED_ENTITIES?}" "${RESOLVE_CONTAINER_ID?}" "${WAZUH_STACK?}"
if [[ -n "${WAZUH_STACK}" ]]; then
	: "${RESOLVE_CONTAINER_ID:?}"
fi
if [[ -n "${OPTED_ENTITIES}" ]]; then
	: "${APP_ENTITY:?}" "${APP_DECODER:?}" "${APP_URL:?}" "${APP_HOST:?}" "${APP_SERVICE?}"
	if [[ -n "${WAZUH_STACK}" ]]; then
		: "${APP_SERVICE:?}"
	fi
fi

RUN="$(date -u +%Y%m%dT%H%M%S)-$$"
LABEL="infinito-wazuh-test=${RUN}"
LOGS_DIR="$(container volume inspect -f '{{.Mountpoint}}' "${MANAGER_LOGS_VOLUME}")"
ARCHIVES="${LOGS_DIR}/archives/archives.json"
ALERTS="${LOGS_DIR}/alerts/alerts.json"

cleanup() {
	container ps -aq --filter "label=${LABEL}" | xargs -r container rm -f >/dev/null
}
trap cleanup EXIT

fail() {
	echo "FAIL: $*" >&2
	exit 1
}

pass() {
	echo "PASS: $*"
}

emit() {
	container run --rm --name="wazuh-test-$2-${RUN}" --label="${LABEL}" \
		--log-driver=journald --log-opt="tag=$1" "${TEST_IMAGE}" echo "$3" >/dev/null
}

# Param: $1 container name of the service.
# Returns: the 12-character ID of its running container; with WAZUH_STACK set, the one of the running swarm task.
container_id() {
	local id
	if [[ -z "${WAZUH_STACK}" ]]; then
		id="$(container inspect --type container -f '{{.Id}}' "$1" | cut -c1-12)" || id=""
	else
		id="$("${RESOLVE_CONTAINER_ID}" "${WAZUH_STACK}" "$1")" || id=""
	fi
	[[ -n "${id}" ]] || fail "could not resolve the running container of $1"
	echo "${id}"
}

# Returns: the other nodes that run a task of APP_SERVICE, comma separated, empty when every task runs on this node.
remote_nodes() {
	local self nodes
	[[ -n "${APP_SERVICE}" ]] || return 0
	self="$(container info --format '{{.Name}}')"
	nodes="$(container service ps --filter desired-state=running --format '{{.Node}}' "${APP_SERVICE}")"
	[[ -n "${self}" && -n "${nodes}" ]] || fail "could not find the node of ${APP_SERVICE}'s running task"
	awk -v self="${self}" '$0 != self && !seen[$0]++ { out = out (out ? ", " : "") $0 } END { print out }' <<<"${nodes}"
}

count_lines() {
	awk -v a="$2" -v b="$3" 'index($0, a) && index($0, b) { n++ } END { print n + 0 }' "$1"
}

# Param: $1 index pattern; $2 query JSON. The credentials reach curl as a config on stdin, never in its argv.
indexer_count() {
	local user="${INDEXER_USER}:${INDEXER_PASSWORD}"
	user="${user//\\/\\\\}"
	printf 'user = "%s"\n' "${user//\"/\\\"}" |
		curl -sk --connect-timeout 10 --max-time 30 -K - -H 'Content-Type: application/json' \
			"${INDEXER_URL}/$1/_count" -d "$2" |
		python3 -c 'import json, sys; print(json.load(sys.stdin)["count"])'
}

# Param: triples of query type, field and value, one bool filter clause each, e.g. term rule.id 100110.
alert_query() {
	python3 -c 'import json, sys; args = sys.argv[1:]; print(json.dumps({"query": {"bool": {"filter": [
		{args[i]: {args[i + 1]: args[i + 2]}} for i in range(0, len(args), 3)]}}}))' "$@"
}

wait_alert() {
	local query attempt
	query="$(alert_query term decoder.name "$1" match_phrase full_log "$2")"
	for ((attempt = 0; attempt < RETRIES; attempt++)); do
		if [[ "$(indexer_count "${ALERTS_INDEX}" "${query}")" -gt 0 ]]; then
			return 0
		fi
		sleep "${SLEEP_SECONDS}"
	done
	fail "no alert with decoder $1 and text '$2' after $((RETRIES * SLEEP_SECONDS)) s"
}

barrier() {
	local text="${CANARY_MARKER} barrier-$1-${RUN}"
	emit "${SELFTEST_TAG}" "barrier-$1" "${text}"
	wait_alert "${SELFTEST_DECODER}" "${text}"
}

check_identical_text() {
	local text="${CANARY_MARKER} B-${RUN}" query
	emit "${SELFTEST_TAG}" b-selftest "${text}"
	emit "${APP_ENTITY}" b-app "${text}"
	wait_alert "${SELFTEST_DECODER}" "${text}"
	wait_alert "${APP_DECODER}" "${text}"
	query="$(alert_query term rule.id "${CANARY_RULE}" match_phrase full_log "${text}")"
	[[ "$(indexer_count "${ALERTS_INDEX}" "${query}")" -eq 2 ]] ||
		fail "B: expected exactly two canary alerts for '${text}'"
	pass "B: identical text from ${SELFTEST_TAG} and ${APP_ENTITY} stays two alerts with their own decoders"
}

check_per_app_switch() {
	local text="J-${RUN}" id name journal
	[[ ",${OPTED_ENTITIES}," != *",${FOREIGN_ENTITY},"* ]] ||
		fail "J: ${FOREIGN_ENTITY} is opted in, so it cannot stand for an excluded app"
	if [[ -n "${OPTED_ENTITIES}" ]]; then
		[[ ",${OPTED_ENTITIES}," == *",${APP_ENTITY},"* ]] || fail "J: ${APP_ENTITY} is not opted in"
		emit "${APP_ENTITY}" j-app "${text} first"
	fi
	emit "${FOREIGN_ENTITY}" j-foreign "${text} first"
	if [[ -n "${OPTED_ENTITIES}" ]]; then
		emit "${APP_ENTITY}" j-app "${text} recreated"
	fi
	emit "${FOREIGN_ENTITY}" j-foreign "${text} recreated"
	journal="$(journalctl --since -10min -o cat "SYSLOG_IDENTIFIER=${FOREIGN_ENTITY}" | grep -cF "${text}")" ||
		fail "J: the excluded tag ${FOREIGN_ENTITY} wrote nothing to journald"
	[[ "${journal}" -eq 2 ]] || fail "J: expected two journald lines from ${FOREIGN_ENTITY}, found ${journal}"
	barrier j
	if [[ -n "${OPTED_ENTITIES}" ]]; then
		[[ "$(count_lines "${ARCHIVES}" "${text}" "\"program_name\":\"${APP_ENTITY}\"")" -eq 2 ]] ||
			fail "J: the opted-in tag ${APP_ENTITY} did not arrive twice"
	fi
	[[ "$(count_lines "${ARCHIVES}" "${text}" "\"program_name\":\"${FOREIGN_ENTITY}\"")" -eq 0 ]] ||
		fail "J: the excluded tag ${FOREIGN_ENTITY} was forwarded"
	for name in ${WAZUH_CONTAINERS//,/ }; do
		id="$(container_id "${name}")"
		[[ "$(count_lines "${ARCHIVES}" "\"program_name\":\"${id}\"" '"location":"journald"')" -eq 0 ]] ||
			fail "J: the logs of ${name} were forwarded"
	done
	if [[ -n "${OPTED_ENTITIES}" ]]; then
		pass "J: only ${APP_ENTITY} is forwarded, also after recreation; ${FOREIGN_ENTITY} and the Wazuh containers are not"
	else
		echo "SKIP: J: no opted-in app, so only the exclusions were checked"
		pass "J: ${FOREIGN_ENTITY} and the Wazuh containers are not forwarded"
	fi
}

check_secrets() {
	local password="SYNTHPW-${RUN}" bearer="SYNTHBEARER-${RUN}" key="SYNTHKEY-${RUN}"
	local reset="SYNTHRESET-${RUN}" confirm="SYNTHCONFIRM-${RUN}" referer="SYNTHREF-${RUN}"
	local secret where barrier_text="${CANARY_MARKER}-i-barrier-${RUN}" remote
	remote="$(remote_nodes)"
	if [[ -n "${remote}" ]]; then
		echo "SKIP: I: ${APP_ENTITY} runs on ${remote}; ${REMOTE_APP_SKIP}, skipping I"
		return 0
	fi
	local -a request=(curl -s --connect-timeout 10 --max-time 30 -o /dev/null -H "Host: ${APP_HOST}")
	"${request[@]}" -d "email=synthetic@example.invalid" -d "password=${password}" "${APP_URL}/login"
	"${request[@]}" -H "Authorization: Bearer ${bearer}" "${APP_URL}/api/v1/accounts/verify_credentials"
	"${request[@]}" "${APP_URL}/api/v1/timelines/home?access_token=${key}"
	"${request[@]}" "${APP_URL}/password/reset/${reset}"
	"${request[@]}" "${APP_URL}/i/confirm-email/${confirm}/${confirm}"
	"${request[@]}" -e "${APP_URL}/password/reset/${referer}" "${APP_URL}/"
	"${request[@]}" "${APP_URL}/${CANARY_MARKER}-i-barrier-${RUN}"
	wait_alert "${APP_DECODER}" "${barrier_text}"
	for secret in "${password}" "${bearer}" "${key}" "${reset}" "${confirm}" "${referer}"; do
		for where in "${ARCHIVES}" "${ALERTS}"; do
			[[ "$(count_lines "${where}" "${secret}" "${secret}")" -eq 0 ]] ||
				fail "I: ${secret%%-*} found in ${where}"
		done
		[[ "$(indexer_count 'wazuh-*' "$(python3 -c 'import json, sys; print(json.dumps(
			{"query": {"query_string": {"query": "\"" + sys.argv[1] + "\""}}}))' "${secret}")")" -eq 0 ]] ||
			fail "I: ${secret%%-*} found in the indexer"
	done
	pass "I: no synthetic credential reached the archives, the alerts or the indexer"
}

if [[ -n "${OPTED_ENTITIES}" ]]; then
	check_identical_text
else
	echo "SKIP: B and I: no opted-in app"
fi
check_per_app_switch
if [[ -n "${OPTED_ENTITIES}" ]]; then
	check_secrets
fi
ALERTS="${ALERTS}" python3 "$(dirname "${BASH_SOURCE[0]}")/deployed_code.py"
