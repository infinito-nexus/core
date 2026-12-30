#!/bin/sh
# Param: $0  name of the PostgreSQL tool this script stands in for
# Param: STUB_ROOT/old/DATABASE  tables and row counts the old server answers with
# Param: STUB_ROOT/new/DATABASE  tables and row counts the new server answers with
# Param: STUB_ROOT/silent  exists while the old server does not answer
# Param: STUB_ROOT/broken  database whose dump fails
# Param: STUB_ROOT/full  exists while no new cluster can be made
# Param: STUB_ROOT/refuses  exists while the new server does not start again once it is loaded
# Param: STAGE/new.log  log of the new server, which writes down every statement
# Param: STUB_ROOT/loaded  what the new server was told to load
# Param: STUB_ROOT/waits  how long pg_ctl was told to wait, one line per start and stop
set -eu

roles="$(dirname "$(readlink -f "$0")")"
side=new
file=""
data=""
entry=""
limit=""
previous=""
for arg in "$@"; do
	case "${arg}" in
	127.0.0.1) side=old ;;
	*.sql) file="$(basename "${arg}")" ;;
	esac
	case "${previous}" in
	-D) data="${arg}" ;;
	-d) entry="${arg}" ;;
	-t) limit="${arg}" ;;
	esac
	previous="${arg}"
done

case "$(basename "$0")" in
pg_isready)
	if [ -e "${STUB_ROOT}/silent" ]; then
		exit 2
	fi
	;;
psql)
	case "${file}" in
	databases.sql) ls "${STUB_ROOT}/old" ;;
	bootstrap.sql) echo taiga | cat - "${roles}/bootstrap_role.sql" ;;
	locale.sql) echo 'UTF8|en_US.utf8|en_US.utf8|c|' ;;
	rows.sql) cat "${STUB_ROOT}/${side}/${PGDATABASE}" ;;
	*)
		input="$(cat)"
		if [ "${input}" = "replaced ${entry}" ]; then
			echo "ERROR:  cannot drop the currently open database" >&2
			exit 3
		fi
		echo "${input}" >>"${STUB_ROOT}/loaded"
		echo "LOG:  statement: ${input}" >>"${STAGE}/new.log"
		;;
	esac
	;;
pg_dumpall)
	cat "${roles}/bootstrap_role.sql" "${roles}/other_roles.sql"
	;;
pg_dump)
	if [ -e "${STUB_ROOT}/broken" ]; then
		echo "pg_dump: error: could not read ${PGDATABASE}" >&2
		exit 1
	fi
	case "$*" in
	*--create*--clean*) echo "replaced ${PGDATABASE}" ;;
	*--create*) echo "created ${PGDATABASE}" ;;
	*) echo "filled ${PGDATABASE}" ;;
	esac
	;;
initdb)
	echo 'initdb: warning: enabling "trust" authentication' >&2
	if [ -e "${STUB_ROOT}/full" ]; then
		echo "initdb: error: No space left on device" >&2
		exit 1
	fi
	mkdir "${data}"
	;;
postgres)
	echo "postgres (PostgreSQL) 19.0"
	;;
pg_ctl)
	echo "${limit}" >>"${STUB_ROOT}/waits"
	if [ -e "${STUB_ROOT}/refuses" ] && [ -e "${STUB_ROOT}/loaded" ]; then
		case "$*" in
		*" start")
			echo "FATAL:  the server refuses to start" >>"${STAGE}/new.log"
			exit 1
			;;
		esac
	fi
	;;
vacuumdb) ;;
*)
	exit 64
	;;
esac
