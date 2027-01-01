# shellcheck shell=sh
# Param: HOST, PORT, USER, PASSWORD  the login of the apps
# Param: BASE_DN  the suffix of the directory
# Param: RUN_ID   unique id of the client; its entry carries it
# Param: MODE     waiting: the client waits for a change of the directory all the time

ANSWER_S=5
PASSWORD_FILE="$(mktemp)"
printf '%s' "${PASSWORD}" >"${PASSWORD_FILE}"

now_ms() {
	date +%s%3N
}

statement() {
	case "$1" in
	open | answered | wait) echo "$1" ;;
	esac
}

ask() {
	tool="$1"
	shift
	stdbuf -oL "${tool}" -x -H "ldap://${HOST}:${PORT}" -D "${USER}" -y "${PASSWORD_FILE}" "$@" 2>/dev/null
}

session() {
	if [ "${MODE}" = waiting ]; then
		ask ldapsearch -E sync=rp -b "${BASE_DN}" "(cn=nothing)" | while read -r line; do
			case "${line}" in
			*"switching to persist stage") echo open ;;
			esac
		done
		return
	fi
	word=open
	ask ldapsearch -LLL -s base -b "" -f - "(|(objectClass=*)(cn=%s))" 1.1 | while read -r line; do
		case "${line}" in
		dn:*)
			echo "${word}"
			word=answered
			;;
		esac
	done
}

send() {
	case "$1" in
	nothing) ask ldapwhoami -o "nettimeout=${ANSWER_S}" >/dev/null ;;
	write)
		name="held-${RUN_ID}-$(now_ms)"
		printf 'dn: cn=%s,ou=failover-check,%s\nobjectClass: device\ncn: %s\n' \
			"${name}" "${BASE_DN}" "${name}" | ask ldapadd -o "nettimeout=${ANSWER_S}" >/dev/null
		;;
	esac
}
