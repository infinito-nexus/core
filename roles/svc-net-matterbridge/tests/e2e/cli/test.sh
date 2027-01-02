#!/usr/bin/env bash
# shellcheck shell=bash
#
# Env (rendered into test.env from templates/test.env.j2):
#   MATTERBRIDGE_CONFIG      path of the configuration inside the container
#   MATTERBRIDGE_CONTAINER   resolved bridge container (CLI_LOCAL_CID)
#   MATTERBRIDGE_LOG_FILTER  path of the log filter inside the container
#   MATTERBRIDGE_PAIRS       number of channel pairs of this deploy
#   MATTERBRIDGE_PORT        port of the health endpoint inside the container
#   MATTERBRIDGE_UID         user id the bridge must run under

set -uo pipefail

FAILED=0

fail() {
	echo "[FAIL] $*" >&2
	FAILED=1
}

# nocheck: container-exec-resolver  address resolved by the caller and passed in
health="$(container exec "${MATTERBRIDGE_CONTAINER}" wget -qO- "http://127.0.0.1:${MATTERBRIDGE_PORT}/api/health")"
[ "${health}" = "OK" ] || fail "the health endpoint answered '${health}', not 'OK'"

# nocheck: container-exec-resolver  address resolved by the caller and passed in
status="$(container exec "${MATTERBRIDGE_CONTAINER}" cat /proc/1/status)"
uid="$(awk '/^Uid:/ { print $2 }' <<<"${status}")"
[ "${uid}" = "${MATTERBRIDGE_UID}" ] || fail "the bridge runs as user '${uid}', not '${MATTERBRIDGE_UID}'"
capabilities="$(awk '/^CapBnd:/ { print $2 }' <<<"${status}")"
[[ "${capabilities}" =~ ^0+$ ]] || fail "the bridge can gain the capabilities '${capabilities}', not none"

# nocheck: container-exec-resolver  address resolved by the caller and passed in
container exec --user 0 "${MATTERBRIDGE_CONTAINER}" touch /written 2>/dev/null &&
	fail "the root file system of the bridge can be written"

# nocheck: container-exec-resolver  address resolved by the caller and passed in
stored="$(container exec "${MATTERBRIDGE_CONTAINER}" cat "${MATTERBRIDGE_CONFIG}" | awk -F'"' '/^Token=/ { print $2 }')"
log="$(container docker logs "${MATTERBRIDGE_CONTAINER}" 2>&1)"
tokens="$(grep '^time=.*Token: ' <<<"${log}")"
shown="$(grep -vcE 'Token: hidden$|^$' <<<"${tokens}")"
[ "${shown}" -eq 0 ] || fail "${shown} lines of the log show a token"
# nocheck: container-exec-resolver  address resolved by the caller and passed in
filtered="$(container exec -i "${MATTERBRIDGE_CONTAINER}" awk -f "${MATTERBRIDGE_LOG_FILTER}" <<<"Token: probe")"
[ "${filtered}" = "Token: hidden" ] || fail "the log filter lets a token through"
# nocheck: container-exec-resolver  address resolved by the caller and passed in
filters="$(container exec "${MATTERBRIDGE_CONTAINER}" sh -c 'grep -l "^awk" /proc/[0-9]*/cmdline')"
[ -n "${filters}" ] || fail "no filter reads the log of the bridge"
if [ "${MATTERBRIDGE_PAIRS}" -gt 0 ]; then
	[ "$(grep -c . <<<"${stored}")" -eq 2 ] || fail "the configuration does not hold the two tokens"
	leaked="$(grep -cF -f <(printf '%s\n' "${stored}") <<<"${log}")"
	[ "${leaked}" -eq 0 ] || fail "${leaked} lines of the log hold a stored token"
fi

[ "${FAILED}" -eq 0 ] && echo "[OK] the bridge is healthy, confined and keeps its tokens out of the log"
exit "${FAILED}"
