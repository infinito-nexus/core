#!/usr/bin/env bash
# Param: STAGE  directory with old/, the served copy of the old cluster; new/, the cluster of the new major, is made in it and removed again when the script fails
# Param: ASSETS  directory with databases.sql, bootstrap.sql, locale.sql, rows.sql and pg_hba.conf
# Param: SUPERUSER  superuser of the old cluster, which answers on 127.0.0.1:5432
# Param: START_SECONDS  how long the old server may stay silent before it counts as dead
# Param: SWITCH_SECONDS  how long the new server may take to start or to stop
# Param: MAX_LOCKS  max_locks_per_transaction of the new server while it loads
set -euo pipefail

: "${STAGE:?STAGE must name the working directory}"
: "${ASSETS:?ASSETS must name the directory with the SQL files}"
: "${SUPERUSER:?SUPERUSER must name a superuser of the old cluster}"
: "${START_SECONDS:?START_SECONDS must limit the wait for the old server}"
: "${SWITCH_SECONDS:?SWITCH_SECONDS must limit the start and the stop of the new server}"
: "${MAX_LOCKS:?MAX_LOCKS must size the lock table of the new server}"

OLD=(-h 127.0.0.1 -p 5432)
NEW=(-h "$(mktemp -d)" -p 5432)
PSQL=(psql -X -v ON_ERROR_STOP=1 -v VERBOSITY=terse)

log() {
	echo "[pg-move] $*"
}

die() {
	echo "[pg-move] ERROR: $*" >&2
	exit 1
}

die_with_log() {
	tail -n 40 "${STAGE}/new.log" >&2
	die "$*"
}

await_old() {
	local silent=0 answer
	while true; do
		answer=0
		pg_isready -q "${OLD[@]}" || answer=$?
		case "${answer}" in
		0) return ;;
		1) silent=0 ;;
		*) silent=$((silent + 1)) ;;
		esac
		((silent < START_SECONDS)) || die "the old server did not start on the copy"
		sleep 1
	done
}

start_new() {
	rm -f "${STAGE}/new.log"
	pg_ctl -D "${STAGE}/new" -w -t "${SWITCH_SECONDS}" -l "${STAGE}/new.log" -o "-c listen_addresses='' -c port=5432 -c unix_socket_directories='${NEW[1]}' -c hba_file='${ASSETS}/pg_hba.conf' -c max_locks_per_transaction=${MAX_LOCKS}" start >/dev/null ||
		die_with_log "the new server did not start"
}

stop_new() {
	pg_ctl -D "${STAGE}/new" -w -t "${SWITCH_SECONDS}" -m fast stop >/dev/null
}

give_room_back() {
	local code=$?
	if ((code == 0)); then
		return
	fi
	if [[ -e "${STAGE}/new/postmaster.pid" ]]; then
		pg_ctl -D "${STAGE}/new" -w -m immediate stop >/dev/null || log "the new server did not stop"
	fi
	rm -rf "${STAGE}/new"
}

count_rows() {
	local database
	while IFS= read -r database; do
		echo "${database}"
		PGDATABASE="${database}" "${PSQL[@]}" "$@" -At -f "${ASSETS}/rows.sql"
	done <"${STAGE}/databases"
}

trap give_room_back EXIT
await_old
mapfile -t bootstrap < <(PGDATABASE=template1 "${PSQL[@]}" "${OLD[@]}" -U "${SUPERUSER}" -At -f "${ASSETS}/bootstrap.sql")
((${#bootstrap[@]} == 2)) || die "the old server names no first superuser"
OLD+=(-U "${bootstrap[0]}")
NEW+=(-U "${bootstrap[0]}")

PGDATABASE=template1 "${PSQL[@]}" "${OLD[@]}" -At -f "${ASSETS}/databases.sql" >"${STAGE}/databases"
count_rows "${OLD[@]}" >"${STAGE}/rows.old"
IFS='|' read -r encoding collate ctype provider locale < <(PGDATABASE=template1 "${PSQL[@]}" "${OLD[@]}" -At -f "${ASSETS}/locale.sql")
initdb=(--username="${bootstrap[0]}" --encoding="${encoding}" --lc-collate="${collate}" --lc-ctype="${ctype}")
case "${provider}" in
c) ;;
i) initdb+=(--locale-provider=icu --icu-locale="${locale}") ;;
b) initdb+=(--locale-provider=builtin --builtin-locale="${locale}") ;;
*) die "unknown locale provider '${provider}'" ;;
esac

log "$(cat "${STAGE}/old/PG_VERSION") -> $(postgres --version): loading $(wc -l <"${STAGE}/databases") databases"
initdb -D "${STAGE}/new" "${initdb[@]}" >"${STAGE}/new.log" 2>&1 || die_with_log "initdb made no new cluster"
cp -p "${STAGE}"/old/{pg_hba.conf,pg_ident.conf,postgresql.auto.conf} "${STAGE}/new/"
start_new
pg_dumpall "${OLD[@]}" --globals-only | grep -vxF -- "${bootstrap[1]}" | "${PSQL[@]}" "${NEW[@]}" -q -d template1 >/dev/null
while IFS= read -r database; do
	create=(--create)
	entry=template1
	if [[ "${database}" == template1 ]]; then
		entry=postgres
	fi
	if [[ "${database}" == postgres || "${database}" == template1 ]]; then
		create+=(--clean)
	fi
	PGDATABASE="${database}" pg_dump "${OLD[@]}" "${create[@]}" | "${PSQL[@]}" "${NEW[@]}" -q -d "${entry}" >/dev/null
done <"${STAGE}/databases"
vacuumdb "${NEW[@]}" --all --analyze-only --quiet
stop_new

start_new
count_rows "${NEW[@]}" >"${STAGE}/rows.new"
stop_new

diff "${STAGE}/rows.old" "${STAGE}/rows.new" >&2 || die "the new cluster does not answer with the same tables and row counts"
log "VERIFIED: $(wc -l <"${STAGE}/databases") databases," \
	"$(awk -F '|' 'NF > 1 { tables++; rows += $NF } END { printf "%d tables, %.0f rows", tables, rows }' "${STAGE}/rows.new") answer the same on both"
