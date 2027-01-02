#!/usr/bin/env bash
# Param: $1                    the start of the test as Unix time
# Param: JENKINS_JOURNAL_TAG   the journald tag of the Jenkins container
# Param: JENKINS_LOG_SERVICE   the Swarm service whose log the manager reads, empty for Compose
# Param: JENKINS_ORIGIN        the public address of Jenkins
# Param: JENKINS_CA_FILE       the CA that signed its certificate, empty for a public one
# Param: JENKINS_ONION_SOCKS   the SOCKS port of Tor, host:port, for an onion address, empty for any other address
# Param: JENKINS_MCP_USERNAME  the account that signs in with a valid API token during the test
# Param: JENKINS_TOR_SOCKS     the Tor SOCKS proxy an onion address needs, empty for any other address
set -euo pipefail

started="${1:?}"
: "${JENKINS_JOURNAL_TAG:?}"
: "${JENKINS_LOG_SERVICE?}"
: "${JENKINS_ORIGIN:?}"
: "${JENKINS_CA_FILE?}"
: "${JENKINS_ONION_SOCKS?}"
: "${JENKINS_MCP_USERNAME:?}"
: "${JENKINS_TOR_SOCKS?}"

WAIT_SECONDS=30
CLAIMED_ADDRESS="192.0.2.66"
REFUSED='^[0-9-]+ [0-9:.]+[+][0-9]{4} \[id=[0-9]+\][[:space:]]INFO[[:space:]]sign-in#refused: account='

if [[ -n "${JENKINS_LOG_SERVICE}" ]] && ! container node ls >/dev/null 2>&1; then
	echo "SKIP: not a swarm manager, the manager of this round measures instead"
	exit 0
fi

jenkins_log() {
	if [[ -n "${JENKINS_LOG_SERVICE}" ]]; then
		container service logs --raw --since "${started}" "${JENKINS_LOG_SERVICE}" 2>&1
	else
		journalctl --since "@${started}" --no-pager --output=cat --identifier="${JENKINS_JOURNAL_TAG}"
	fi
}

tls_args=()
if [[ -n "${JENKINS_CA_FILE}" ]]; then
	tls_args=(--cacert "${JENKINS_CA_FILE}")
fi
if [[ -n "${JENKINS_TOR_SOCKS}" ]]; then
	tls_args+=(--max-time 120 --proxy "socks5h://${JENKINS_TOR_SOCKS}")
fi

account="sign-in-probe-$(cat /proc/sys/kernel/random/uuid)"
blanks="$(printf '\xc2\xa0%.0s' {1..200})"
status="$(curl --silent --show-error --proxy "${JENKINS_ONION_SOCKS:+socks5h://${JENKINS_ONION_SOCKS}}" --max-time 30 --retry 3 --retry-all-errors --retry-delay 2 --output /dev/null --write-out '%{http_code}' "${tls_args[@]}" \
	--user "${blanks}${account}:wrong" --header "X-Forwarded-For: ${CLAIMED_ADDRESS}" --header "Forwarded: for=${CLAIMED_ADDRESS}" \
	"${JENKINS_ORIGIN}/whoAmI/api/json")"
if [[ "${status}" != "401" ]]; then
	echo "FAIL: a wrong password was answered with ${status}, expected 401" >&2
	exit 1
fi

deadline=$((SECONDS + WAIT_SECONDS))
until refused="$(jenkins_log | grep -E "${REFUSED}\"${account}\" address=[0-9a-f.:]+\$")"; do
	if ((SECONDS >= deadline)); then
		echo "FAIL: the refused sign-in of ${account} is missing in the log of ${JENKINS_JOURNAL_TAG}" >&2
		exit 1
	fi
	sleep 1
done

if [[ "${refused}" == *"${CLAIMED_ADDRESS}"* ]]; then
	echo "FAIL: the line names the address the visitor claimed" >&2
	exit 1
fi
if jenkins_log | grep -E "${REFUSED}\"${JENKINS_MCP_USERNAME}\" " >/dev/null; then
	echo "FAIL: a sign-in with a valid API token of ${JENKINS_MCP_USERNAME} was logged as refused" >&2
	exit 1
fi
echo "sign-in log OK: ${refused#*INFO?}"
