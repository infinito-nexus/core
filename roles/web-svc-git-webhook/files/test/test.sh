#!/usr/bin/env bash
# shellcheck shell=bash
#
# web-svc-git-webhook role test, dev and CI only (criterion G, webhook part):
#   every watched GitHub event, signed like GitHub signs it, is accepted by the deployed receiver and logged;
#   unsigned, wrongly signed, replayed, oversized and malformed requests are refused and logged;
#   a push to a repository's default branch whose commit has no merged pull request is logged as a direct push,
#   checked through a second, throwaway receiver that asks a local GitHub API stub instead of api.github.com;
#   the deployed settings check, run against a host-local API stub, reports nothing for a matching state, one finding
#   per drifted field for a drifted state, and a failed check (not "no drift") for a rejected token and a rate limit.
#   Every outcome is checked as a JSON line in journald under its tag, and no secret or payload text reaches journald.
#   When the Wazuh manager runs on this host (WAZUH_MANAGER_LOCAL=true), each logged outcome must also raise its alert.
#
# Env (all required; the role's test.env carries them):
#   API_TIMEOUT              seconds the throwaway receiver's GitHub API request may take
#   TAG                      the receiver's journald tag, its application_id
#   DEFAULT_BRANCH           the default branch the synthetic payloads give their repository
#   PACKAGE_HOST             the git provider package on the host, mounted next to the receiver
#   PACKAGE_TARGET           where the receiver's container mounts the git provider package
#   MANAGER_LOGS_VOLUME      the Docker volume holding the Wazuh manager's logs; empty without a local manager
#   MAX_BYTES                the receiver's body limit
#   RECEIVER_HOST            Host header of the receiver's vhost
#   RECEIVER_IMAGE           image the receiver runs in
#   RECEIVER_PATH            path GitHub posts to
#   RECEIVER_PORT            port the receiver listens on inside its container
#   RECEIVER_SCRIPT          the receiver script on the host
#   RECEIVER_TARGET          where the receiver's container mounts the receiver script
#   RECEIVER_URL             the deployed receiver's local base URL
#   RETRIES, SLEEP_SECONDS   polling for a journald line or an alert
#   SETTINGS_DRIFT_RULE, SETTINGS_PRT_RULE, SETTINGS_FAILED_RULE, SETTINGS_UNSUPPORTED_RULE
#                            the Wazuh rule IDs of a drifted field, an enabled pull_request_target, a failed check and a
#                            setting the provider cannot report
#   SETTINGS_SCRIPT          the deployed git settings check
#   SETTINGS_TAG             the journald tag the settings check logs under
#   WAZUH_MANAGER_LOCAL      true when the deployment runs the Wazuh manager on this host, else false
#   WEBHOOK_SECRET           the deployed receiver's webhook secret

set -euo pipefail

HERE="$(dirname "$(realpath "${BASH_SOURCE[0]}")")"

: "${API_TIMEOUT:?}" "${TAG:?}" "${PACKAGE_HOST:?}" "${PACKAGE_TARGET:?}" "${RECEIVER_TARGET:?}" "${DEFAULT_BRANCH:?}" "${MANAGER_LOGS_VOLUME?}" "${MAX_BYTES:?}" "${RECEIVER_HOST:?}"
: "${RECEIVER_IMAGE:?}" "${RECEIVER_PATH:?}" "${RECEIVER_PORT:?}" "${RECEIVER_SCRIPT:?}" "${RECEIVER_URL:?}"
: "${RETRIES:?}" "${SETTINGS_SCRIPT:?}" "${SETTINGS_TAG:?}" "${SLEEP_SECONDS:?}" "${WAZUH_MANAGER_LOCAL:?}"
: "${SETTINGS_DRIFT_RULE:?}" "${SETTINGS_PRT_RULE:?}" "${SETTINGS_FAILED_RULE:?}" "${SETTINGS_UNSUPPORTED_RULE:?}"
: "${WEBHOOK_SECRET:?}"

fail() {
	echo "FAIL: $*" >&2
	exit 1
}

pass() {
	echo "PASS: $*"
}

case "${WAZUH_MANAGER_LOCAL}" in
true)
	: "${MANAGER_LOGS_VOLUME:?}"
	ALERTS="$(container volume inspect -f '{{.Mountpoint}}' "${MANAGER_LOGS_VOLUME}")/alerts/alerts.json"
	;;
false)
	ALERTS=""
	echo "INFO: no Wazuh manager on this host; checking journald only"
	;;
*) fail "WAZUH_MANAGER_LOCAL must be true or false, got '${WAZUH_MANAGER_LOCAL}'" ;;
esac

RUN="$(date -u +%Y%m%dT%H%M%S)-$$"
START="$(date +%s)"
LABEL="infinito-git-webhook-test=${RUN}"
NETWORK="git-webhook-test-${RUN}"
STUB_SECRET="stub-secret-${RUN}"
export STUB_SECRET
BODY_FILE="$(mktemp)"
MERGED_SHA="1111111111111111111111111111111111111111"
DIRECT_SHA="2222222222222222222222222222222222222222"
TIMEOUT="$((RETRIES * SLEEP_SECONDS))"
STUB_PORT=8080


SETTINGS_DIR="$(mktemp -d)"
cleanup() {
	local pid_file
	rm -f "${BODY_FILE}"
	for pid_file in "${SETTINGS_DIR}/stub.pid" "${SETTINGS_DIR}/forge.pid"; do
		if [[ -f "${pid_file}" ]]; then
			kill "$(cat "${pid_file}")" 2>/dev/null || [[ $? -eq 1 ]]
		fi
	done
	rm -rf "${SETTINGS_DIR}"
	container ps -aq --filter "label=${LABEL}" | xargs -r container rm -f >/dev/null
	if container network inspect "${NETWORK}" >/dev/null 2>&1; then
		container network rm "${NETWORK}" >/dev/null
	fi
}
trap cleanup EXIT

payload() {
	python3 "${HERE}/payload.py" "$1" "${DEFAULT_BRANCH}" "$2" "${RUN}"
}

# Param: $1 the webhook secret, handed to python3 in its environment, never in its argv; stdin the body to sign.
sign() {
	SIGN_SECRET="$1" python3 "${HERE}/sign.py"
}

post() {
	local url="$1" secret="$2" event="$3" delivery="$4" body="$5" signature="${6-}" status
	printf '%s' "${body}" >"${BODY_FILE}"
	if [[ "${signature}" == "" ]]; then
		signature="$(sign "${secret}" <"${BODY_FILE}")"
	fi
	if [[ "${signature}" == "none" ]]; then
		status="$(curl -s --connect-timeout 10 --max-time 30 -o /dev/null -w '%{http_code}' -H "Host: ${RECEIVER_HOST}" -H "X-GitHub-Event: ${event}" \
			-H "X-GitHub-Delivery: ${delivery}" -H 'Content-Type: application/json' --data-binary "@${BODY_FILE}" "${url}")"
	else
		status="$(curl -s --connect-timeout 10 --max-time 30 -o /dev/null -w '%{http_code}' -H "Host: ${RECEIVER_HOST}" -H "X-GitHub-Event: ${event}" \
			-H "X-GitHub-Delivery: ${delivery}" -H "X-Hub-Signature-256: ${signature}" -H 'Content-Type: application/json' \
			--data-binary "@${BODY_FILE}" "${url}")"
	fi
	echo "${status}"
}

expect_status() {
	[[ "$1" == "$2" ]] || fail "$3: HTTP $1, expected $2"
	pass "$3: HTTP $1"
}

# Param: $1 journald tag; $2 JSON list of records, each a subset of fields one logged JSON line must carry.
expect_journal() {
	python3 "${HERE}/expect_journal.py" "$1" "${START}" "${TIMEOUT}" "$2" || fail "journald under $1"
}

wait_alert() {
	local delivery="$1" rule="$2" attempt
	for ((attempt = 1; attempt <= RETRIES; attempt++)); do
		if python3 "${HERE}/alert_seen.py" "${ALERTS}" "${delivery}" "${rule}"; then
			pass "rule ${rule} for ${delivery}"
			return 0
		fi
		sleep "${SLEEP_SECONDS}"
	done
	fail "no alert ${rule} for ${delivery}"
}

DEPLOYED="${RECEIVER_URL}${RECEIVER_PATH}"

declare -A RULES=(
	[ping]=101101 ["push-forced"]=101110 ["push-deleted"]=101111 ["push-workflow"]=101112
	[branch_protection_rule]=101120 [repository_ruleset]=101121 [member]=101130 [organization]=101131
	[deploy_key]=101133 [secret_scanning_alert]=101140 [dependabot_alert]=101141
)
declare -A REJECTED=(
	[ping]="replay:101161" [unsigned]="unsigned:101160" [signature]="signature:101160"
	[oversized]="oversized:101162" [malformed]="malformed:101163"
)

for case in "${!RULES[@]}"; do
	event="${case%%-*}"
	delivery="test-${RUN}-${case}"
	expect_status "$(post "${DEPLOYED}" "${WEBHOOK_SECRET}" "${event}" "${delivery}" "$(payload "${case}" "${DIRECT_SHA}")")" 202 "${case} accepted"
done

expect_status "$(post "${DEPLOYED}" "${WEBHOOK_SECRET}" ping "test-${RUN}-ping" "$(payload ping "${DIRECT_SHA}")")" 409 "replay"
expect_status "$(post "${DEPLOYED}" "${WEBHOOK_SECRET}" ping "test-${RUN}-unsigned" "$(payload ping "${DIRECT_SHA}")" none)" 401 "unsigned"
expect_status "$(post "${DEPLOYED}" "${WEBHOOK_SECRET}" ping "test-${RUN}-signature" "$(payload ping "${DIRECT_SHA}")" "sha256=$(printf '0%.0s' {1..64})")" 401 "signature"
expect_status "$(post "${DEPLOYED}" "${WEBHOOK_SECRET}" ping "test-${RUN}-oversized" "$(head -c "$((MAX_BYTES + 1))" /dev/zero | tr '\0' 'x')")" 413 "oversized"
expect_status "$(post "${DEPLOYED}" "${WEBHOOK_SECRET}" ping "test-${RUN}-malformed" "not json")" 400 "malformed"

expect_journal "${TAG}" "$(python3 "${HERE}/delivery_records.py" "${RUN}" "${#RULES[@]}" "${!RULES[@]}" "${!REJECTED[@]}" "${REJECTED[@]}")"

if [[ -n "${ALERTS}" ]]; then
	for case in "${!RULES[@]}"; do
		wait_alert "test-${RUN}-${case}" "${RULES[${case}]}"
	done
	for delivery in "${!REJECTED[@]}"; do
		wait_alert "test-${RUN}-${delivery}" "${REJECTED[${delivery}]#*:}"
	done
	wait_alert "test-${RUN}-push-forced" 101114
fi

container network create --label "${LABEL}" "${NETWORK}" >/dev/null
container run --detach --name="github-api-stub-${RUN}" --label="${LABEL}" --network="${NETWORK}" \
	--network-alias=github-api-stub "${RECEIVER_IMAGE}" python3 -c "$(<"${HERE}/merged_pr_stub.py")" "${MERGED_SHA}" "${DEFAULT_BRANCH}" "${STUB_PORT}" >/dev/null
GITLAB_SIGNING_TOKEN="whsec_$(printf '%s' "${STUB_SECRET}" | base64 -w0)"
STUB_PROVIDERS="$(python3 "${HERE}/stub_providers.py" "${STUB_SECRET}" "${GITLAB_SIGNING_TOKEN}" "http://github-api-stub:${STUB_PORT}")"
container run --detach --name="git-webhook-test-${RUN}" --label="${LABEL}" --network="${NETWORK}" \
	--log-driver=journald --log-opt="tag=${TAG}" --publish="127.0.0.1::${RECEIVER_PORT}" \
	--volume="${RECEIVER_SCRIPT}:${RECEIVER_TARGET}:ro" --volume="${PACKAGE_HOST}:${PACKAGE_TARGET}:ro" \
	--env=WEBHOOK_PROVIDERS="${STUB_PROVIDERS}" --env=WEBHOOK_PORT="${RECEIVER_PORT}" \
	--env=WEBHOOK_MAX_BYTES="${MAX_BYTES}" --env=WEBHOOK_STATE_DB=/tmp/deliveries.sqlite --env=WEBHOOK_REPLAY_DAYS=1 \
	--env=WEBHOOK_API_TIMEOUT="${API_TIMEOUT}" \
	--env=WEBHOOK_PR_ATTEMPTS=2 --env=WEBHOOK_PR_DELAY=1 --env=WEBHOOK_PR_QUEUE=8 --env=PYTHONUNBUFFERED=1 \
	"${RECEIVER_IMAGE}" python3 "${RECEIVER_TARGET}" >/dev/null
STUB_URL="http://$(container port "git-webhook-test-${RUN}" "${RECEIVER_PORT}/tcp" | head -1)${RECEIVER_PATH}"
for ((attempt = 1; attempt <= RETRIES; attempt++)); do
	curl -sf --connect-timeout 5 --max-time 10 -o /dev/null "${STUB_URL%"${RECEIVER_PATH}"}/healthz" && break
	sleep "${SLEEP_SECONDS}"
done

expect_status "$(post "${STUB_URL}" "${STUB_SECRET}" push "test-${RUN}-direct" "$(payload push-forced "${DIRECT_SHA}")")" 202 "direct push accepted"
expect_status "$(post "${STUB_URL}" "${STUB_SECRET}" push "test-${RUN}-merged" "$(payload push-forced "${MERGED_SHA}")")" 202 "merged push accepted"
expect_journal "${TAG}" "[
	{\"gh_kind\": \"direct_push\", \"gh_delivery\": \"test-${RUN}-direct\", \"gh_result\": \"no_pr\", \"gh_commits\": \"${DIRECT_SHA}\"},
	{\"gh_kind\": \"direct_push\", \"gh_delivery\": \"test-${RUN}-merged\", \"gh_result\": \"ok\", \"gh_commits\": \"${MERGED_SHA}\"}
]"
if [[ -n "${ALERTS}" ]]; then
	wait_alert "test-${RUN}-direct" 101113
fi

# Param: $1 provider (gitea or gitlab); $2 base URL of the receiver; $3 delivery; $4 commit; $5 how to sign: valid, bad or none.
forge_post() {
	SIGN_SECRET="${STUB_SECRET}" GITLAB_SIGNING_TOKEN="${GITLAB_SIGNING_TOKEN}" python3 "${HERE}/forge/post.py" "$@" "${DEFAULT_BRANCH}"
}

RECEIVER_BASE="${STUB_URL%"${RECEIVER_PATH}"}"
for forge in gitea gitlab; do
	expect_status "$(forge_post "${forge}" "${RECEIVER_BASE}" "test-${RUN}-${forge}-direct" "${DIRECT_SHA}" valid)" 202 "${forge} direct push accepted"
	expect_status "$(forge_post "${forge}" "${RECEIVER_BASE}" "test-${RUN}-${forge}-merged" "${MERGED_SHA}" valid)" 202 "${forge} merged push accepted"
	expect_status "$(forge_post "${forge}" "${RECEIVER_BASE}" "test-${RUN}-${forge}-unsigned" "${DIRECT_SHA}" none)" 401 "${forge} unsigned"
	expect_status "$(forge_post "${forge}" "${RECEIVER_BASE}" "test-${RUN}-${forge}-signature" "${DIRECT_SHA}" bad)" 401 "${forge} signature"
done
expect_journal "${TAG}" "$(python3 "${HERE}/forge/records.py" "${RUN}" "${DIRECT_SHA}" "${MERGED_SHA}")"
if [[ -n "${ALERTS}" ]]; then
	for forge in gitea gitlab; do
		wait_alert "test-${RUN}-${forge}-direct" 101113
		wait_alert "test-${RUN}-${forge}-unsigned" 101160
	done
fi

python3 "${HERE}/settings/stub.py" "${SETTINGS_DIR}/port" "${DEFAULT_BRANCH}" &
echo $! >"${SETTINGS_DIR}/stub.pid"
for ((attempt = 1; attempt <= RETRIES; attempt++)); do
	[[ -s "${SETTINGS_DIR}/port" ]] && break
	sleep "${SLEEP_SECONDS}"
done
[[ -s "${SETTINGS_DIR}/port" ]] || fail "the GitHub settings API stub did not start"
printf 'stub-token' >"${SETTINGS_DIR}/token"

for mode in match drift fail; do
	python3 "${HERE}/expected_state.py" "${SETTINGS_DIR}/${mode}.json" "${mode}-${RUN}" github
	python3 "${SETTINGS_SCRIPT}" --provider=github --api-url="http://127.0.0.1:$(cat "${SETTINGS_DIR}/port")" --token-file="${SETTINGS_DIR}/token" \
		--plain-http-host=127.0.0.1 --expected="${SETTINGS_DIR}/${mode}.json" --tag="${SETTINGS_TAG}" --timeout=10 >"${SETTINGS_DIR}/${mode}.out" ||
		fail "the GitHub settings check exited non-zero for ${mode}"
done

python3 "${HERE}/settings/summary.py" "${SETTINGS_DIR}" "${RUN}" || fail "GitHub settings check output"

python3 "${HERE}/forge/stub.py" "${SETTINGS_DIR}/forge-port" "${DEFAULT_BRANCH}" &
echo $! >"${SETTINGS_DIR}/forge.pid"
for ((attempt = 1; attempt <= RETRIES; attempt++)); do
	[[ -s "${SETTINGS_DIR}/forge-port" ]] && break
	sleep "${SLEEP_SECONDS}"
done
[[ -s "${SETTINGS_DIR}/forge-port" ]] || fail "the Gitea and GitLab settings API stub did not start"
for forge in gitea gitlab; do
	python3 "${HERE}/expected_state.py" "${SETTINGS_DIR}/${forge}.json" "forge-${forge}-${RUN}" "${forge}"
	python3 "${SETTINGS_SCRIPT}" --provider="${forge}" --api-url="http://127.0.0.1:$(cat "${SETTINGS_DIR}/forge-port")/${forge}" \
		--token-file="${SETTINGS_DIR}/token" --plain-http-host=127.0.0.1 --expected="${SETTINGS_DIR}/${forge}.json" --tag="${SETTINGS_TAG}" --timeout=10 \
		>"${SETTINGS_DIR}/${forge}.out" || fail "the ${forge} settings check exited non-zero"
done
kill "$(cat "${SETTINGS_DIR}/forge.pid")" 2>/dev/null || [[ $? -eq 1 ]]

python3 "${HERE}/forge/summary.py" "${SETTINGS_DIR}" || fail "Gitea and GitLab settings check output"

expect_journal "${SETTINGS_TAG}" "$(python3 "${HERE}/json_lines.py" \
	"${SETTINGS_DIR}/match.out" "${SETTINGS_DIR}/drift.out" "${SETTINGS_DIR}/fail.out")"

if [[ -n "${ALERTS}" ]]; then
	python3 "${HERE}/settings/alerts.py" "${ALERTS}" "${SETTINGS_DIR}" "${RUN}" "${TIMEOUT}" || fail "GitHub settings alerts"
fi

echo "PASS: web-svc-git-webhook"
