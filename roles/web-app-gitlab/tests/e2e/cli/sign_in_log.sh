#!/usr/bin/env bash
# Param: GITLAB_JOURNAL_TAG   the journald tag of every GitLab container
# Param: GITLAB_LOG_SERVICES  the Swarm services whose log the manager reads, separated by commas, empty for Compose
# Param: GITLAB_ORIGIN        the public address of GitLab
# Param: GITLAB_CA_FILE       the CA that signed its certificate, empty for a public one
# Param: GITLAB_ONION_SOCKS   the SOCKS port of Tor, host:port, for an onion address, empty for any other address
set -euo pipefail

: "${GITLAB_JOURNAL_TAG:?}"
: "${GITLAB_LOG_SERVICES?}"
: "${GITLAB_ORIGIN:?}"
: "${GITLAB_CA_FILE?}"
: "${GITLAB_ONION_SOCKS?}"

WAIT_SECONDS=60
CLAIMED_ADDRESS="192.0.2.66"

IFS=, read -r -a services <<<"${GITLAB_LOG_SERVICES}"
if ((${#services[@]} > 0)) && ! container node ls >/dev/null 2>&1; then
	echo "SKIP: not a swarm manager, the manager of this round measures instead"
	exit 0
fi

account="sign-in-probe-$(cat /proc/sys/kernel/random/uuid)"
padding="$(printf '<%.0s' {1..3000})"
started="$(date +%s)"

gitlab_log() {
	if ((${#services[@]} == 0)); then
		journalctl --since "@${started}" --no-pager --output=cat --identifier="${GITLAB_JOURNAL_TAG}"
		return
	fi
	local service
	for service in "${services[@]}"; do
		container service logs --raw --since "${started}" "${service}" 2>&1
	done
}

tls_args=()
if [[ -n "${GITLAB_CA_FILE}" ]]; then
	tls_args=(--cacert "${GITLAB_CA_FILE}")
fi

status="$(curl --silent --show-error --proxy "${GITLAB_ONION_SOCKS:+socks5h://${GITLAB_ONION_SOCKS}}" --max-time 30 --retry 3 --retry-all-errors --retry-delay 2 --output /dev/null --write-out '%{http_code}' "${tls_args[@]}" \
	--user "${account}${padding}:wrong" --header "X-Forwarded-For: ${CLAIMED_ADDRESS}" \
	"${GITLAB_ORIGIN}/jwt/auth?service=container_registry&probe=query-${account}")"
if [[ "${status}" != "401" ]]; then
	echo "FAIL: a wrong password was answered with ${status}, expected 401" >&2
	exit 1
fi

deadline=$((SECONDS + WAIT_SECONDS))
until refused="$(gitlab_log | grep -F "\"http_user\":\"${account}")"; do
	if ((SECONDS >= deadline)); then
		echo "FAIL: the refused sign-in of ${account} is missing in the log of ${GITLAB_JOURNAL_TAG}" >&2
		exit 1
	fi
	sleep 1
done

if [[ "${refused}" != *'"remote_ip":"'* ]]; then
	echo "FAIL: the line was split before the address of the visitor" >&2
	exit 1
fi
if [[ "${refused}" == *"${CLAIMED_ADDRESS}"* ]]; then
	echo "FAIL: the line names the address the visitor claimed" >&2
	exit 1
fi
if gitlab_log | grep -F "query-${account}" >/dev/null; then
	echo "FAIL: the log holds the query of the request" >&2
	exit 1
fi
echo "sign-in log OK: ${account} is named with the address of the visitor"
