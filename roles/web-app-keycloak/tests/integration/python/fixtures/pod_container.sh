#!/bin/sh
# Env: STUB_STATE folder that keeps the realm and the arguments of every call.
# Env: STUB_ADMIN and STUB_PASSWORD of the permanent admin, as the pod knows them.
printf '%s\n' "$*" >>"$STUB_STATE/argv"
if [ "$1" != exec ]; then
	echo healthy
	exit 0
fi
shift
while [ "${1#-}" != "$1" ]; do
	shift
done
[ "$1" = web-app-keycloak/keycloak ] || exit 125
shift
case "$*" in
"/opt/keycloak/bin/kcadm.sh get realms/"*) test -f "$STUB_STATE/realm" ;;
"/opt/keycloak/bin/kcadm.sh create realms -f -") cat >"$STUB_STATE/realm" ;;
"printenv "* | "bash "*)
	KEYCLOAK_PERMANENT_ADMIN_USERNAME=$STUB_ADMIN KEYCLOAK_PERMANENT_ADMIN_PASSWORD=$STUB_PASSWORD exec "$@"
	;;
esac
