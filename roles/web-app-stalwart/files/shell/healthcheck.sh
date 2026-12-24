#!/bin/sh
# Param: $1 - "health" fails only while the server itself is down, "login" also
#             while logins cannot use the OIDC directory
# Param: STALWART_LOCAL_BASE_URL  - the server's own HTTP listener
# Param: STALWART_PROCESS_ID      - the server's process, which reloads on SIGHUP
# Param: STALWART_LOGIN_PROBE     - mail address whose sign-in server is asked for
# Param: STALWART_OIDC_ISSUER     - the Keycloak issuer, empty without SSO
# Param: STALWART_OIDC_DISCOVERY  - the issuer's discovery document
# Param: STALWART_OIDC_PROXY      - proxy that reaches the issuer, empty for none
set -eu

case "${1:-}" in
health) login_required=false ;;
login) login_required=true ;;
*)
	echo "usage: healthcheck.sh health|login" >&2
	exit 2
	;;
esac

ask_stalwart() {
	curl -sS -f --noproxy '*' --max-time 5 "$@"
}

login_server() {
	ask_stalwart "${STALWART_LOCAL_BASE_URL}/api/discover/${STALWART_LOGIN_PROBE}"
}

names_issuer() {
	printf '%s' "$1" | tr -d '[:space:]' | grep -qF "\"issuer\":\"${STALWART_OIDC_ISSUER}\""
}

logins_fail() {
	echo "Logins fail: $1"
	if "${login_required}"; then
		exit 1
	fi
	exit 0
}

ask_stalwart -o /dev/null "${STALWART_LOCAL_BASE_URL}/healthz/live" || exit 1
if [ -z "${STALWART_OIDC_ISSUER}" ]; then
	exit 0
fi

answer=$(login_server) || logins_fail "Stalwart does not say which sign-in server it uses."
if names_issuer "${answer}"; then
	exit 0
fi

answer=$(curl -ksS -f --connect-timeout 5 --max-time 10 --proxy "${STALWART_OIDC_PROXY}" "${STALWART_OIDC_DISCOVERY}") ||
	logins_fail "${STALWART_OIDC_DISCOVERY} does not answer."
names_issuer "${answer}" || logins_fail "${STALWART_OIDC_DISCOVERY} does not name ${STALWART_OIDC_ISSUER} as its issuer."

kill -HUP "${STALWART_PROCESS_ID}" || logins_fail "Stalwart takes no signal to reload its settings."
give_up=$(($(date +%s) + 40))
until names_issuer "$(login_server)"; do
	if [ "$(date +%s)" -ge "${give_up}" ]; then
		logins_fail "Stalwart did not connect to ${STALWART_OIDC_ISSUER} within 40 seconds of a reload. The next check looks again, and the log of Stalwart names the reason."
	fi
	sleep 1
done
echo "Logins work again: Stalwart reconnected to ${STALWART_OIDC_ISSUER}."
