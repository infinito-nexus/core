#!/usr/bin/env bash
# Param:
#   FAKE_NETWORKS  a folder with one file per network that exists
#   FAKE_CALLS     a file that gets every call
set -euo pipefail

printf '%s\n' "$*" >>"${FAKE_CALLS}"
case "$1 $2" in
"network create")
	touch "${FAKE_NETWORKS}/$3"
	echo "$3"
	;;
"network rm") rm "${FAKE_NETWORKS}/$3" ;;
"network inspect") echo 172.20.0.1 ;;
"run --detach") echo alertmanager-1 ;;
"inspect --format") echo 172.20.0.3 ;;
esac
