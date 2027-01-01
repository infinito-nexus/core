# shellcheck shell=sh
# Param: HOST, PORT, USER, PASSWORD, DATABASE  the login of the app
# Param: RUN_ID      unique id of the client; its row carries it
# Param: WAIT_S      seconds the answer takes in the mode waiting
# Param: STATEMENTS  folder with the SQL files of this client

# shellcheck disable=SC2153  # PASSWORD comes from the sourced SECRET_FILE
PGPASSWORD="${PASSWORD}"
export PGPASSWORD

now_ms() {
	date +%s%3N
}

statement() {
	cat "${STATEMENTS}/$1.sql"
}

session() {
	psql "host=${HOST} port=${PORT} user=${USER} dbname=${DATABASE} keepalives=0 tcp_user_timeout=0" \
		-qAt -v ON_ERROR_STOP=1 -v "run=${RUN_ID}" -v "wait_seconds=${WAIT_S}" 2>&1
}

send() {
	statement "$1" | session
}
