#!/bin/sh
# Param $1: main domain the network has in the database
# Param $2: base URL it gets, without a slash at its end
# Param $3: folder of WordPress
# Param $4: domain below which members have their own sites, empty for none
# Param $5 and following: domains of the other sites of the network
set -eu

# Exception: infinito-network-origins.php, which wp loads, reads this list and would answer for the old onion address with a site the database does not have yet
export INFINITO_NETWORK_BASE_URLS=

replace() {
	if ! report="$(wp search-replace "$@" --regex --regex-flags=i --network --precise --skip-columns=guid --report-changed-only --url="${url}" --path="${html}" 2>&1)"; then
		printf '%s\n' "${report}" >&2
		exit 1
	fi
	printf '%s\n' "${report}"
	case "${report}" in
	*"Deadlock found"* | *"Lock wait timeout"* | *"gone away"* | *"Lost connection"* | *"Error updating column 'domain'"*)
		echo "The database refused a part of the move, so ${old} stays the address of the network. Deploy again." >&2
		exit 1
		;;
	esac
}

lower() {
	printf '%s' "$1" | tr '[:upper:]' '[:lower:]'
}

sites() {
	wp site list --field=domain --url="${url}" --path="${html}"
}

escape() {
	printf '%s' "$1" | sed 's/[.]/\\./g'
}

holds() {
	printf '%s\n' "${held}" | grep -qE "^($1)\$"
}

follow() {
	if holds "$1${tail}"; then
		moved="${moved}|$1"
	fi
}

old="$(lower "$1")" base="$2" html="$3" members="$4"
shift 4
new="${base#*://}"

from="${old}" to="${new}"
while [ "${from#*.*.}" != "${from}" ] && [ "${to#*.*.}" != "${to}" ] && [ "${from%%.*}" = "${to%%.*}" ]; do
	from="${from#*.}" to="${to#*.}"
done

url="${old}"
if ! held="$(sites)"; then
	url="${new}"
	held="$(sites)"
fi
held="$(lower "${held}")"
tail="$(escape "${from}")"
main="$(escape "${old%"${from}"}")"
moved="${main}"
for site in "$@"; do
	follow "$(escape "${site}.")${main}"
	head="${site%".${to}"}"
	case " ${new} $* " in
	*" ${head}.${from} "*) ;;
	*) [ "${head}" = "${site}" ] || follow "$(escape "${head}.")" ;;
	esac
done
if [ -n "${members}" ] && [ "${members%".${to}"}" != "${members}" ]; then
	follow "[a-z0-9-]+\\.$(escape "${members%"${to}"}")"
fi

for site in ${held}; do
	target="${site%"${from}"}${to}"
	if [ "${site}" = "${target}" ] || ! printf '%s\n' "${site}" | grep -qE "^(${moved})${tail}\$"; then
		continue
	fi
	case " $* " in
	*" ${site} "*)
		if [ "${site}" != "${old}" ]; then
			echo "The network cannot move to ${new}: ${site} would follow it to ${target}, but domains.canonical still declares it." >&2
			exit 1
		fi
		;;
	esac
	if holds "$(escape "${target}")"; then
		echo "The network cannot move ${site} to ${target}, which is a site of its own already. Keep ${old} as the first entry of domains.canonical, or remove that site first." >&2
		exit 1
	fi
done

host="(${moved})${tail}(?![A-Za-z0-9_@-]|%40|\\.[A-Za-z0-9])"
name="(?:(?<![A-Za-z0-9._@-])(?<![^/\\\\]/)(?<![^/\\\\]\\\\/)|(?<=%2[Ff]%2[Ff]))${host}"
prefix="$(wp config get table_prefix --path="${html}")"
replace "https?(://|:\\\\/\\\\/|%3[Aa]%2[Ff]%2[Ff])${host}" "${base%%://*}\${1}\${2}${to}"
replace "${name}" "\${1}${to}" --skip-tables="${prefix}blogs,${prefix}site"
replace "${name}" "\${1}${to}" "${prefix}blogs"
url="${new}"
replace "${name}" "\${1}${to}" "${prefix}site"
