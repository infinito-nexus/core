# nocheck: mirrored-unit-test - a real shell runs it in roles/svc-db-redis/tests/integration/python/files/kubernetes/test_held_client.py
# shellcheck shell=sh
# Param: HOST, PORT, USER, PASSWORD  the login of the app
# Param: RUN_ID      unique id of the client; its key carries it
# Param: WAIT_S      seconds the answer takes in the mode waiting

ANSWER_S=5
GONE_LOOKS=5
CR="$(printf '\r')"

# shellcheck disable=SC2153  # PASSWORD comes from the sourced SECRET_FILE
REDISCLI_AUTH="${PASSWORD}"
export REDISCLI_AUTH

now_ms() {
	read -r up _ </proc/uptime
	frac="${up#*.}"
	echo "$((${up%.*} * 1000 + ${frac#0} * 10 + EPOCH_OFFSET_MS))"
}

second="$(date +%s)"
while [ "$(date +%s)" = "${second}" ]; do :; done
EPOCH_OFFSET_MS=0
EPOCH_OFFSET_MS=$(((second + 1) * 1000 - $(now_ms)))

statement() {
	case "$1" in
	open | answered) echo "ECHO $1" ;;
	wait) echo "BLPOP failover:nothing:${RUN_ID} ${WAIT_S}" ;;
	nothing) echo PING ;;
	write) echo "SET failover:held:${RUN_ID} 1" ;;
	esac
}

connection() {
	cat /proc/net/tcp* | awk -v port=":$(printf '%04X' "${PORT}")" '
		substr($3, length($3) - 4) == port { found[$4] = 1 }
		END { print ("08" in found) ? "closed" : ("01" in found || "02" in found) ? "open" : "gone" }'
}

stays() {
	gone=0
	while kill -0 "$1" 2>/dev/null && [ "${gone}" -lt "${GONE_LOOKS}" ]; do
		case "$(connection)" in
		closed) return ;;
		open) gone=0 ;;
		*) gone=$((gone + 1)) ;;
		esac
		sleep 0.2
	done
}

session() {
	ended="$(mktemp -u)"
	{
		printf 'AUTH %s %s\n' "${USER}" "${PASSWORD}"
		cat
		until [ -e "${ended}" ]; do sleep 0.2; done
	} | {
		exec 3<&0
		nc "${HOST}" "${PORT}" <&3 &
		held=$!
		stays "${held}"
		kill "${held}" 2>/dev/null
		touch "${ended}"
	} | while read -r line; do echo "${line%"${CR}"}"; done
}

send() {
	answer="$(statement "$1" | timeout "${ANSWER_S}" redis-cli -h "${HOST}" -p "${PORT}" --raw 2>&1)"
	[ "${answer}" = PONG ] || [ "${answer}" = OK ]
}
