#!/bin/bash
printf '%s\n' "$*" >>"${STUB_LOG}/mc"
if [ "$1 $2" = "alias set" ]; then
	IFS= read -r password
	printf '%s' "${password}" >"${STUB_LOG}/password"
	printf 'alias\n' >"${MC_CONFIG_DIR}/config.json"
	exit 0
fi
[ -f "${MC_CONFIG_DIR}/config.json" ] || exit 1
# shellcheck disable=SC2016
case "$*" in
"admin policy create "*) printf '%s' "$(</dev/stdin)" >"${STUB_LOG}/policy" ;;
"admin user svcacct info "*) exit "${STUB_ACCOUNT_RC}" ;;
"admin user svcacct add "*)
	while [ "$1" != "--policy" ]; do shift; done
	printf '%s' "$(<"$2")" >"${STUB_LOG}/policy"
	;;
"anonymous get "*) printf 'Access permission for `%s` is `%s`\n' "$3" "${STUB_ACCESS}" ;;
esac
