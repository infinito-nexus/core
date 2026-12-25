#!/usr/bin/env bash
# Param: $0              the program it stands in for, as <versions>/<major>/bin/<program>
# Param: STUB_LOG        file that gets `<major> <program> <arguments>` per call
# Param: STUB_CHECKSUMS  data page checksum version of the old cluster
# Param: STUB_PROVIDER   locale provider of the old cluster: c, i, b
# Param: STUB_FAILING    `<program>` or `<program> <last argument>` that fails
set -euo pipefail

program="${0##*/}"
major="${0%/bin/*}"
major="${major##*/}"
{
	printf '%s %s' "${major}" "${program}"
	printf ' %q' "$@"
	echo
} >>"${STUB_LOG:?}"

value_of() {
	local flag="$1"
	shift
	while (($#)); do
		if [[ "$1" == "${flag}" ]]; then
			printf '%s' "$2"
			return
		fi
		shift
	done
}

if [[ "${STUB_FAILING}" == "${program}" || "${STUB_FAILING}" == "${program} ${*: -1}" ]]; then
	case "${program}" in
	pg_ctl) echo "FATAL: the reason of the server" >"$(value_of -l "$@")" ;;
	pg_upgrade)
		report="$(value_of -D "$@")/pg_upgrade_output.d/run"
		mkdir -p "${report}"
		echo "could not load library postgis-3" >"${report}/loadable_libraries.txt"
		;;
	esac
	exit 1
fi

case "${program}" in
psql)
	case "${*: -1}" in
	*server_version_num*) echo "${major}0004" ;;
	*pg_authid*) echo "site owner" ;;
	*pg_encoding_to_char*) echo UTF8 ;;
	*datcollate*) echo de_DE.utf8 ;;
	*datctype*) echo C.UTF-8 ;;
	*datlocprovider*) ((major >= 15)) && echo "${STUB_PROVIDER}" ;;
	*daticulocale*) ((major >= 15 && major < 17)) && echo icu-locale ;;
	*datlocale*) ((major >= 17)) && echo new-locale ;;
	*) exit 1 ;;
	esac
	;;
pg_controldata) printf 'pg_control version number: 1300\nData page checksum version:           %s\n' "${STUB_CHECKSUMS}" ;;
initdb)
	data="$(value_of -D "$@")"
	echo "${major}" >"${data}/PG_VERSION"
	echo "rules of initdb" >"${data}/pg_hba.conf"
	;;
pg_upgrade)
	[[ "${*: -1}" != "--link" ]] || echo "rm -rf old" >delete_old_cluster.sh
	;;
esac
