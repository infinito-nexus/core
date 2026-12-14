#!/usr/bin/env bash
# shellcheck shell=bash
#
# web-app-wazuh role test, dev and CI only (criteria B, I, J):
#   B  the same message text from the self-test tag and an app tag stays two alerts, one per tag
#   J  only a collected tag is forwarded, also after its container is recreated; a tag no
#      deployed app logs under and the Wazuh containers' own logs never are
#   I  the synthetic credentials of the app's own secret probes appear nowhere in Wazuh
#   G  the deployed code check and FIM report a throwaway checkout's findings (deployed_code.py)
# Without an app that opts in with rules, B, I and J's app half skip, and I also skips for an
# app without secret probes; an app whose tasks run on another swarm node fails I; the self-test canary, J's exclusions and G still run, in compose
# and in swarm.
#
# Env (all required; the role's test.env carries them):
#   ALERTS_INDEX              the indexer's alert index pattern
#   APP_TAG, APP_DECODER      an opted-in app's journald tag and parent decoder; set only with one
#   APP_SECRET_PROBES         that app's secret probes as a JSON list; [] skips I (secret_probes.py)
#   APP_URL, APP_HOST         that app's local HTTP port and its Host header
#   APP_SERVICE               that app's swarm service; empty in compose mode
#   CANARY_MARKER, CANARY_RULE  the canary text and the self-test canary rule
#   DEPLOYED_CODE_PROOF, DEPLOYED_CODE_SCRIPT, DEPLOYED_CODE_TAG  see deployed_code.py
#   COLLECTED_TAGS            every collected tag, comma separated
#   FOREIGN_TAG               a role's tag the agent does not collect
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

HERE="$(dirname "$(realpath "${BASH_SOURCE[0]}")")"

: "${ALERTS_INDEX:?}" "${CANARY_MARKER:?}" "${CANARY_RULE:?}" "${FOREIGN_TAG:?}" "${COLLECTED_TAGS?}"
: "${INDEXER_URL:?}" "${INDEXER_USER:?}" "${INDEXER_PASSWORD:?}" "${MANAGER_LOGS_VOLUME:?}"
: "${SELFTEST_TAG:?}" "${SELFTEST_DECODER:?}" "${RETRIES:?}" "${SLEEP_SECONDS:?}"
: "${TEST_IMAGE:?}" "${WAZUH_CONTAINERS:?}" "${REMOTE_APP_SKIP:?}"
: "${RESOLVE_CONTAINER_ID?}" "${WAZUH_STACK?}"
APP_TAG="${APP_TAG-}"
if [[ -n "${WAZUH_STACK}" ]]; then
	: "${RESOLVE_CONTAINER_ID:?}"
fi
if [[ -n "${APP_TAG}" ]]; then
	: "${APP_DECODER:?}" "${APP_SECRET_PROBES:?}" "${APP_URL:?}" "${APP_HOST:?}" "${APP_SERVICE?}"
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
		python3 "${HERE}/indexer_query.py" count
}

# Param: triples of query type, field and value, one bool filter clause each, e.g. term rule.id 100110.
alert_query() {
	python3 "${HERE}/indexer_query.py" filter "$@"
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
	emit "${APP_TAG}" b-app "${text}"
	wait_alert "${SELFTEST_DECODER}" "${text}"
	wait_alert "${APP_DECODER}" "${text}"
	query="$(alert_query term rule.id "${CANARY_RULE}" match_phrase full_log "${text}")"
	[[ "$(indexer_count "${ALERTS_INDEX}" "${query}")" -eq 2 ]] ||
		fail "B: expected exactly two canary alerts for '${text}'"
	pass "B: identical text from ${SELFTEST_TAG} and ${APP_TAG} stays two alerts with their own decoders"
}

check_per_app_switch() {
	local text="J-${RUN}" id name journal
	[[ ",${COLLECTED_TAGS}," != *",${FOREIGN_TAG},"* ]] ||
		fail "J: ${FOREIGN_TAG} is collected, so it cannot stand for a tag the agent leaves out"
	if [[ -n "${APP_TAG}" ]]; then
		[[ ",${COLLECTED_TAGS}," == *",${APP_TAG},"* ]] || fail "J: ${APP_TAG} is not collected"
		emit "${APP_TAG}" j-app "${text} first"
	fi
	emit "${FOREIGN_TAG}" j-foreign "${text} first"
	if [[ -n "${APP_TAG}" ]]; then
		emit "${APP_TAG}" j-app "${text} recreated"
	fi
	emit "${FOREIGN_TAG}" j-foreign "${text} recreated"
	journal="$(journalctl --since -10min -o cat "SYSLOG_IDENTIFIER=${FOREIGN_TAG}" | grep -cF "${text}")" ||
		fail "J: the left-out tag ${FOREIGN_TAG} wrote nothing to journald"
	[[ "${journal}" -eq 2 ]] || fail "J: expected two journald lines from ${FOREIGN_TAG}, found ${journal}"
	barrier j
	if [[ -n "${APP_TAG}" ]]; then
		[[ "$(count_lines "${ARCHIVES}" "${text}" "\"program_name\":\"${APP_TAG}\"")" -eq 2 ]] ||
			fail "J: the collected tag ${APP_TAG} did not arrive twice"
	fi
	[[ "$(count_lines "${ARCHIVES}" "${text}" "\"program_name\":\"${FOREIGN_TAG}\"")" -eq 0 ]] ||
		fail "J: the left-out tag ${FOREIGN_TAG} was forwarded"
	for name in ${WAZUH_CONTAINERS//,/ }; do
		id="$(container_id "${name}")"
		[[ "$(count_lines "${ARCHIVES}" "\"program_name\":\"${id}\"" '"location":"journald"')" -eq 0 ]] ||
			fail "J: the logs of ${name} were forwarded"
	done
	if [[ -n "${APP_TAG}" ]]; then
		pass "J: ${APP_TAG} is forwarded, also after recreation; ${FOREIGN_TAG} and the Wazuh containers are not"
	else
		echo "SKIP: J: no app opts in with rules, so only the exclusions were checked"
		pass "J: ${FOREIGN_TAG} and the Wazuh containers are not forwarded"
	fi
}

check_secrets() {
	local secret where barrier_text="${CANARY_MARKER}-i-barrier-${RUN}" remote
	local -a secrets
	remote="$(remote_nodes)"
	[[ -z "${remote}" ]] ||
		fail "I: ${APP_TAG} runs on ${remote}, but the agent reads only this node's journal; ${REMOTE_APP_SKIP}, so a multi-node swarm is not covered (059 E)"
	if [[ "${APP_SECRET_PROBES}" == "[]" ]]; then
		echo "SKIP: I: ${APP_TAG} declares no files/wazuh/secret_probes.yml"
		return 0
	fi
	mapfile -t secrets < <(python3 "${HERE}/secret_probes.py" "${APP_SECRET_PROBES}" "${APP_URL}" "${APP_HOST}" "${RUN}") ||
		fail "I: the secret probes of ${APP_TAG} could not be sent"
	[[ "${#secrets[@]}" -gt 0 ]] || fail "I: the secret probes of ${APP_TAG} carried no secret"
	curl -s --connect-timeout 10 --max-time 30 -o /dev/null -H "Host: ${APP_HOST}" "${APP_URL}/${CANARY_MARKER}-i-barrier-${RUN}"
	wait_alert "${APP_DECODER}" "${barrier_text}"
	for secret in "${secrets[@]}"; do
		for where in "${ARCHIVES}" "${ALERTS}"; do
			[[ "$(count_lines "${where}" "${secret}" "${secret}")" -eq 0 ]] ||
				fail "I: ${secret%%-*} found in ${where}"
		done
		[[ "$(indexer_count 'wazuh-*' "$(python3 "${HERE}/indexer_query.py" phrase "${secret}")")" -eq 0 ]] ||
			fail "I: ${secret%%-*} found in the indexer"
	done
	pass "I: none of the ${#secrets[@]} synthetic credentials of ${APP_TAG} reached the archives, the alerts or the indexer"
}

if [[ -n "${APP_TAG}" ]]; then
	check_identical_text
else
	echo "SKIP: B and I: no app opts in with rules"
fi
check_per_app_switch
if [[ -n "${APP_TAG}" ]]; then
	check_secrets
fi
ALERTS="${ALERTS}" python3 "${HERE}/deployed_code.py"
