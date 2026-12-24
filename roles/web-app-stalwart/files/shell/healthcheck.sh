#!/bin/sh
# Params:
#   HEALTHCHECK_URL: where Stalwart answers inside its container.
#   HEALTHCHECK_ADDRESS: any address of the mail domain.
#   HEALTHCHECK_ISSUER: the discovery document of Keycloak, empty without SSO.
#   HEALTHCHECK_PROXY: the SOCKS proxy to Keycloak, empty for the direct way.
#   HEALTHCHECK_RELOAD: the JMAP request that makes Stalwart read its settings again.
#   STALWART_RECOVERY_ADMIN: user:password of the administrator.
set -eu

curl -fsS --noproxy '*' -m 5 -o /dev/null "${HEALTHCHECK_URL}/healthz/live" || exit 1
[ -n "${HEALTHCHECK_ISSUER}" ] || exit 0

# Exception: Stalwart asks Keycloak for 30 seconds after its start and never again, then it names its own /login here.
signin="$(curl -fsS --noproxy '*' -m 5 "${HEALTHCHECK_URL}/api/discover/${HEALTHCHECK_ADDRESS}")" || exit 0
case "${signin}" in
*'"authorization_endpoint":"/login"'*) ;;
*) exit 0 ;;
esac

curl -fsS -m 15 -o /dev/null --proxy "${HEALTHCHECK_PROXY}" "${HEALTHCHECK_ISSUER}" || exit 0
printf 'Authorization: Basic %s' "$(printf '%s' "${STALWART_RECOVERY_ADMIN}" | base64 -w 0)" |
	curl -fsS --noproxy '*' -m 30 -H @- -H 'Content-Type: application/json' -d "${HEALTHCHECK_RELOAD}" "${HEALTHCHECK_URL}/jmap/" || exit 0
