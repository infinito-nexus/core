#!/bin/bash
# Param: $1            `cp` and `exec` act on this machine, `run` as the one-shot container
# Param: $STUB_LOG     file every `run` is appended to
# Param: $STUB_TABLES  number of tables the database reports
# Param: $STUB_FAIL    `probe`, `install` or `update`: the one-shot container that fails
# Param: $MYSQL_PWD, $MW_DB_PASSWORD, $MW_ADMIN_PASSWORD  reach a container only when `-e` names them
case "$1" in
cp) exec cp "$2" "${3#*:}" ;;
exec) exec bash -c "${*: -1}" ;;
esac
case " $* " in
*" mariadb -h "*) step=probe ;;
*"/run.php install "*) step=install ;;
*"/run.php update "*) step=update ;;
*) exit 2 ;;
esac
echo "$step: $*" >>"$STUB_LOG"
[ "$step" != "$STUB_FAIL" ] || exit 1
expected=$MW_DB_PASSWORD
for name in MYSQL_PWD MW_DB_PASSWORD MW_ADMIN_PASSWORD; do
	case " $* " in
	*" -e $name "*) ;;
	*) unset "$name" ;;
	esac
done
case "$step" in
probe) [ "$MYSQL_PWD" != "$expected" ] || echo "$STUB_TABLES" ;;
install)
	while [ "$1" != bash ]; do
		[ $# -gt 0 ] || exit 2
		shift
	done
	exec "$@"
	;;
esac
