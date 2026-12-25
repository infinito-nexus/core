#!/usr/bin/env bash
# Param: STUB_ENGINE  folder with
#   role             the superuser's name
#   password         its password
#   hba_path         path of pg_hba.conf
#   loaded_hba       the rules of the last reload; TCP logins are checked against them
#   alter_failures   how many ALTER USER still fail
#   alter_is_lost    present when ALTER USER reports success without an effect
set -euo pipefail

host=""
role=""
target=""
query=""
while (($#)); do
	case "$1" in
	-h) host="$2" ;;
	-U) role="$2" ;;
	-v) [[ "$2" != role=* ]] || target="${2#role=}" ;;
	-Atc) query="$2" ;;
	esac
	shift 2
done
[[ "${role}" == "$(<"${STUB_ENGINE:?}/role")" ]]

if [[ -n "${host}" ]]; then
	network=all
	[[ "${host}" != "127.0.0.1" ]] || network=127.0.0.1/32
	method="$(awk -v network="${network}" \
		'$1 == "host" && ($4 == network || $4 == "all") { print $5; exit }' "${STUB_ENGINE}/loaded_hba")"
	[[ "${method}" == "trust" || "${PGPASSWORD}" == "$(<"${STUB_ENGINE}/password")" ]]
	exit
fi

case "${query}" in
"SHOW hba_file;") cat "${STUB_ENGINE}/hba_path" ;;
"SELECT pg_reload_conf();") cp "$(<"${STUB_ENGINE}/hba_path")" "${STUB_ENGINE}/loaded_hba" ;;
"")
	password=""
	statement=""
	while IFS= read -r line; do
		# shellcheck disable=SC2016
		case "${line}" in
		'\set password `'*'`')
			line="${line#*\`}"
			password="$(bash -c "${line%\`}")"
			;;
		*) statement+="${line} " ;;
		esac
	done
	[[ "${statement}" == *":\"role\""*"PASSWORD :'password'"* && "${target}" == "${role}" ]] || exit 3
	failures="$(<"${STUB_ENGINE}/alter_failures")"
	if ((failures > 0)); then
		echo "$((failures - 1))" >"${STUB_ENGINE}/alter_failures"
		exit 3
	fi
	[[ -e "${STUB_ENGINE}/alter_is_lost" ]] || printf '%s' "${password}" >"${STUB_ENGINE}/password"
	;;
*) exit 1 ;;
esac
