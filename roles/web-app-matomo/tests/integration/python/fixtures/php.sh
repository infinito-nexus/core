#!/bin/sh
set -e
case "$1" in
"") cat >/dev/null && env | sed -n 's/^\(MATOMO_[A-Z_]*\)=..*/\1/p' ;;
*/console) echo "Everything is already up to date" ;;
*) exit 1 ;;
esac
