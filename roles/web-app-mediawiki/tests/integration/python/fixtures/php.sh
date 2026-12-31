#!/bin/sh
set -e
called=$2
case "$2" in
sql)
	echo "    [state] => absent"
	if [ -f "$WIKI/tables" ]; then echo "    [held] => 64"; else echo "    [held] => 0"; fi
	;;
createAndPromote) echo "Creating and promoting User:" ;;
install)
	[ ! -e "${MW_CONFIG_FILE:?}" ]
	while [ $# -gt 0 ]; do
		case "$1" in
		--dbpassfile | --passfile) cat "$2" >>"$WIKI/passwords" && echo >>"$WIKI/passwords" ;;
		esac
		shift
	done
	touch "$WIKI/tables"
	;;
update) [ -f "$WIKI/tables" ] ;;
*) exit 1 ;;
esac
echo "$called" >>"$WIKI/calls"
