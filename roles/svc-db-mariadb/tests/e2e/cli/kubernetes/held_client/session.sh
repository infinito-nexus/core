# shellcheck shell=sh
# Param: HOST, PORT, USER, PASSWORD, DATABASE  the login of the app
# Param: RUN_ID      unique id of the client; its row carries it
# Param: WAIT_S      seconds the answer takes in the mode waiting
# Param: STATEMENTS  folder with the SQL files of this client

# shellcheck disable=SC2153  # PASSWORD comes from the sourced SECRET_FILE
MYSQL_PWD="${PASSWORD}"
export MYSQL_PWD

now_ms() {
	date +%s%3N
}

statement() {
	cat "${STATEMENTS}/$1.sql"
}

session() {
	mariadb --host="${HOST}" --port="${PORT}" --user="${USER}" \
		--batch --skip-column-names --unbuffered --skip-reconnect \
		--init-command="SET @run = '${RUN_ID}', @wait_seconds = ${WAIT_S}" "${DATABASE}" 2>&1
}

send() {
	statement "$1" | session
}
